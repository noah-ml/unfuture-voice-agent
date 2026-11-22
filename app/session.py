"""One call: connects the browser, the ear (STT), the brain (Claude) and the mouth (TTS).

Fast path:  Browser --audio--> Deepgram STT --turn finished--> Claude Haiku --sentences--> TTS --audio--> Browser
Slow path:  after every agent reply, Claude Sonnet updates the interview state in the background (analyst.py).
End:        the agent summarises and says goodbye; meanwhile Claude calls save_result; the call is stored.
"""
import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections import deque
from dataclasses import asdict
from datetime import datetime

import aiohttp
from anthropic import AsyncAnthropic
from fastapi import WebSocket

from . import tracing
from .analyst import analyze, save_result
from .endcheck import founder_done
from .config import APP_VERSION, MIC_SAMPLE_RATE, Settings
from .interview import Interview, topics_from
from .llm import stream_sentences
from .prompts import CALL_STARTED, greeting, system_prompt
from .storage import save_call
from .stt import DeepgramSTT, TurnAssembler, TurnEvent
from .tts import DeepgramTTS, TempoStretcher, make_tts
from .usage import UsageMeter

log = logging.getLogger("call")

BARGE_IN_WORDS = 2       # founder must say at least this many words to interrupt the agent while it speaks
WATCHDOG_SILENCE_S = 2.0 # founder spoke last, nobody answers, this much silence -> answer anyway (never stall)
END_CHECK_WAIT_S = 0.4   # first sound ready, end check still running: wait at most this long for it (D46)
HOLD_CONFIRM_MAX_S = 1.2 # held answer: wait at most this much longer for Deepgram to confirm the silence (D39)
# Sentence without . ? ! -> the founder may be thinking: the answer is prepared at once but speaks only after
# Settings.unfinished_silence_s of silence ("Geduld", 1-2 s, D35). The watchdog uses the same time if no end signal comes.


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class AudioClock:
    """Translates Deepgram's audio time ("word ended at 12.4 s of the stream") into our own clock.

    We note when each audio piece arrived and how many samples had arrived by then. That lets us
    measure the real latency: founder's last word -> agent's first sound.
    """

    def __init__(self, sample_rate: int):
        self.sample_rate = sample_rate
        self.samples = 0
        self.marks: deque[tuple[int, float]] = deque(maxlen=6000)  # ~5 min of 50 ms pieces

    def add(self, n_bytes: int):
        self.samples += n_bytes // 2
        self.marks.append((self.samples, time.perf_counter()))

    def wall_time(self, audio_seconds: float) -> float:
        target = audio_seconds * self.sample_rate
        for samples, arrived in self.marks:
            if samples >= target:
                # this piece arrived when its last sample was recorded; step back to the target sample
                return arrived - (samples - target) / self.sample_rate
        return time.perf_counter()


async def _fixed(sentences: list[str]):
    for s in sentences:
        yield s


class CallSession:
    def __init__(self, ws: WebSocket, http: aiohttp.ClientSession, claude: AsyncAnthropic, settings: Settings):
        self.ws = ws
        self.http = http
        self.claude = claude
        self.s = settings
        self.stt = DeepgramSTT(http, settings)
        self.tts = make_tts(http, settings)
        self.turns = TurnAssembler()
        self.clock = AudioClock(MIC_SAMPLE_RATE)
        self.interview = Interview(topics_from(settings.topics))   # question catalogue from the settings
        self.messages: list[dict] = [{"role": "user", "content": CALL_STARTED}]  # what Claude sees
        self.transcript: list[dict] = []   # what we store: who said what, when
        self.latencies: list[dict] = []
        self.usage = UsageMeter()          # tokens, audio seconds, characters -> cost of this call (D32)
        self.started_at = _now()
        # Phoenix groups all spans of this call under this id (only used when tracing is on, D44)
        self.trace_session = f"call-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
        self.send_lock = asyncio.Lock()
        self.reply_task: asyncio.Task | None = None
        self.warm_task: asyncio.Task | None = None
        self.analysis_task: asyncio.Task | None = None
        self.analysis_dirty = False
        self.result_task: asyncio.Task | None = None
        self.final_task: asyncio.Task | None = None
        self.finish_task: asyncio.Task | None = None
        self.stt_task: asyncio.Task | None = None
        self.browser_playing = False
        self.reply_audio_started = False   # has the founder already heard anything of the current reply?
        self.reply_metrics: dict | None = None   # timing of the current reply (None for the greeting)
        self.last_activity = time.perf_counter() # last sign that the founder is speaking
        self.watchdog_task: asyncio.Task | None = None
        self.turn_no = 0
        self.turn_open = False            # last founder message may still grow (agent hasn't answered it yet, D36)
        self.finalized_at = -1.0          # heard_until when we last sent Finalize (once per pause, D37)
        self.state = ""

    # ---------- lifecycle ----------
    async def run(self):
        with tracing.call_session(self.trace_session):   # tasks started inside inherit the session
            await self._run()

    async def _run(self):
        await self.ws.accept()
        # outdated page -> it reloads itself; the active voice is shown in the footer
        await self._send({"type": "hello", "version": APP_VERSION, "voice": self.tts.label})
        try:
            if not await self._wait_for_start():
                return
            await self.stt.connect()
            self.stt_task = asyncio.create_task(self._stt_loop())
            prewarm = asyncio.create_task(self._prewarm_claude())  # noqa: F841 - runs in the background
            await self._send({"type": "state", **self.interview.snapshot()})
            self.reply_task = asyncio.create_task(self._speak(_fixed([greeting(self.s)])))
            self.watchdog_task = asyncio.create_task(self._watchdog())
            await self._browser_loop()
        except Exception:
            log.exception("call failed")
            with contextlib.suppress(Exception):
                await self._send({"type": "error", "text": "Interner Fehler – bitte Gespräch neu starten."})
        finally:
            for task in (self.reply_task, self.analysis_task, self.watchdog_task):
                if task:
                    task.cancel()
            await self._stop_listening()
            if self.turn_no > 0 and self.final_task is None:  # tab closed mid-call: still store it
                with contextlib.suppress(Exception):
                    await self._finalize("disconnected")
            log.info("call ended after %d founder turns", self.turn_no)

    async def _wait_for_start(self) -> bool:
        while True:
            msg = await self.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return False
            if msg.get("text") and json.loads(msg["text"]).get("type") == "start":
                return True

    async def _prewarm_claude(self):
        """Open the connection to Claude before the first real request (saves the TLS handshake). Free."""
        with contextlib.suppress(Exception):
            await self.claude.messages.count_tokens(model=self.s.llm_model,
                                                    messages=[{"role": "user", "content": "Hallo"}])

    # ---------- browser -> server ----------
    async def _browser_loop(self):
        while True:
            msg = await self.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if msg.get("bytes") is not None:                 # microphone audio
                self.clock.add(len(msg["bytes"]))
                await self.stt.send_audio(msg["bytes"])
            elif msg.get("text"):
                event = json.loads(msg["text"])
                if event.get("type") == "stop":             # stop button: store what we have, then end
                    if self._replying():
                        self.reply_task.cancel()
                    await self._stop_listening()  # otherwise Deepgram times out while we save
                    await self._finalize("stopped")
                    await self._send({"type": "ended"})
                    return
                if event.get("type") == "playback_idle":   # browser finished playing all audio
                    self.browser_playing = False
                    if not self._replying() and self.final_task is None:
                        await self._status("listening")

    # ---------- Deepgram -> server ----------
    async def _stt_loop(self):
        try:
            async for msg in self.stt.messages():
                events = self.turns.feed(msg)
                if self._should_finalize():
                    # Deepgram's own end signal is late (room noise, result cadence): ask for the final text now
                    self.finalized_at = self.turns.heard_until
                    log.info("pause of %.2f s after the last word - asked Deepgram to finalize",
                             self.turns.quiet_after_words())
                    await self.stt.finalize()
                for ev in events:
                    if ev.kind == "speech_started":
                        # Voice activity only extends the silence timer. It must NOT discard an answer:
                        # with a real microphone, breathing and room noise trigger it (Mac test: +2 s per turn).
                        self.last_activity = time.perf_counter()
                    elif ev.kind == "interim":
                        await self._send({"type": "user_interim", "text": ev.text})
                        words = len(ev.text.split())
                        if words:
                            self.last_activity = time.perf_counter()
                        if self._replying() and not self.reply_audio_started and words >= 1:
                            await self._drop_prepared_reply()
                        elif self._agent_active() and words >= BARGE_IN_WORDS:
                            await self._interrupt()
                    else:
                        await self._on_turn_end(ev)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("speech recognition failed")
        if self.final_task is None:  # an unexpected disconnect, not the end of the call
            await self._send({"type": "error", "text": "Spracherkennung getrennt – bitte Gespräch neu starten."})

    async def _stop_listening(self):
        if self.stt_task is not None:
            self.stt_task.cancel()
        await self.stt.close()

    async def _on_turn_end(self, ev: TurnEvent):
        if self.final_task is not None:  # call is already being wrapped up
            return
        metrics = {"turn_end_seen": time.perf_counter(), "speech_end": self.clock.wall_time(ev.speech_end),
                   "via": ev.via,
                   # unfinished sentence: prepare the answer now, but speak only after this much silence (D35)
                   "hold_s": 0.0 if ev.complete else self.s.unfinished_silence_s}
        self.warm_task = asyncio.create_task(self.tts.warm_up())  # runs while Claude thinks
        if self._agent_active():
            await self._interrupt()
        if self.result_task is not None:  # founder added something after the goodbye started: redo the result
            self.result_task.cancel()
            self.result_task = None
        self.last_activity = time.perf_counter()
        merged = self._record_founder_turn(ev.text)
        # the bubble stays open until the agent really answers (_commit_turn) - it may still grow
        await self._send({"type": "user_interim", "text": ev.text})
        log.info("founder: %s%s%s", ev.text, "  [continued - same message]" if merged else "",
                 "" if ev.complete else "  [unfinished - answer prepared, held]")
        if ev.complete and self.s.end_check:   # D46: done in content, or just a pause between sentences?
            question = next((m["content"] for m in reversed(self.messages) if m["role"] == "assistant"), "")
            metrics["end_check"] = asyncio.create_task(founder_done(self.claude, question, self.messages[-1]["content"]))
        self.reply_task = asyncio.create_task(self._reply(metrics))

    def _should_finalize(self) -> bool:
        """Something was said that no turn_end covers, and Deepgram has already processed finalize_gap_s of
        audio after the last word without a new one: a real pause. Once per pause."""
        return (self.final_task is None and self.turns.has_pending_speech()
                and self.turns.quiet_after_words() >= self.s.finalize_gap_s
                and self.turns.heard_until != self.finalized_at)

    def _record_founder_turn(self, text: str) -> bool:
        """One founder turn = one message (D36), also when it arrives in pieces: if the agent hasn't answered
        the last founder message yet, `text` (which already contains it) replaces it. Returns True if merged."""
        if self.turn_open and self.messages[-1]["role"] == "user":
            self.messages[-1]["content"] = text
            self.transcript[-1]["text"] = text
            return True
        self.turn_no += 1
        self._add_message("user", text)
        self.turn_open = True
        return False

    async def _commit_turn(self):
        """The agent starts speaking its answer: the founder's turn is final (one message, one bubble)."""
        if not self.turn_open:
            return
        self.turn_open = False
        self.turns.commit()
        await self._send({"type": "user_final", "text": self.messages[-1]["content"], "turn": self.turn_no})

    def _add_message(self, role: str, text: str):
        self.messages.append({"role": role, "content": text})
        self.transcript.append({"role": "agent" if role == "assistant" else "founder", "text": text, "at": _now()})

    # ---------- reply: brain -> mouth (fast path) ----------
    async def _reply(self, metrics: dict):
        with tracing.span("turn", input=self.messages[-1]["content"], **{
                "turn.number": self.turn_no, "turn.via": metrics.get("via"),
                "interview.current_topic": self.interview.current_topic or "none"}):
            await self._reply_traced(metrics)

    async def _reply_traced(self, metrics: dict):
        self.reply_audio_started = False
        self.reply_metrics = metrics
        await self._status("thinking")
        closing = self.interview.should_close(self.turn_no)
        tracing.annotate(**{"turn.closing": closing})
        if closing and self.result_task is None:
            # Goodbye takes ~10 s to speak; the result (~7 s) is built in parallel, so nobody waits at the end.
            self.result_task = asyncio.create_task(self._save_result())
        prompt = system_prompt(self.s, self.interview.briefing(self.turn_no))
        sentences = stream_sentences(self.claude, self.s, prompt, list(self.messages), metrics,
                                     on_usage=lambda model, u: self.usage.add_claude("reply", model, u))
        await self._speak(sentences, metrics)
        if closing and self.finish_task is None:  # goodbye was spoken completely (not interrupted)
            self.finish_task = asyncio.create_task(self._finish_call())

    async def _speak(self, sentences, metrics: dict | None = None):
        """Speaks sentences as they arrive. A queue lets Claude write sentence 2 while sentence 1 is spoken."""
        queue: asyncio.Queue = asyncio.Queue()

        async def produce():
            try:
                async for sentence in sentences:
                    if metrics is not None:
                        metrics.setdefault("first_sentence", time.perf_counter())
                    await queue.put(sentence)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # LLM error: tell the browser, keep the call alive
                log.exception("reply generation failed")
                await queue.put(e)
            finally:
                await sentences.aclose()
                queue.put_nowait(None)

        producer = asyncio.create_task(produce())
        spoken: list[str] = []
        try:
            while (item := await queue.get()) is not None:
                if isinstance(item, Exception):
                    await self._send({"type": "error", "text": "Antwort konnte nicht erzeugt werden."})
                    continue
                await self._say_safely(item, metrics if not spoken else None, spoken[-1] if spoken else "")
                spoken.append(item)
            await self._send({"type": "agent_done", "turn": self.turn_no})
            if not self.browser_playing:
                await self._status("listening")
        finally:
            producer.cancel()
            tracing.annotate(output=" ".join(spoken), **{"reply.sentences_spoken": len(spoken)})
            if spoken:  # keep what was actually said in the history, also when interrupted
                self._add_message("assistant", " ".join(spoken))
                self._schedule_analysis()

    async def _say_safely(self, sentence: str, metrics: dict | None, previous: str = ""):
        """If the voice provider fails (wrong key, quota, outage), switch to the fallback voice and go on.
        Without this, one failed request would silently end the answer and the page would hang."""
        try:
            await self._say(sentence, metrics, previous)
            return
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.error("voice failed: %s", e)
            if isinstance(self.tts, DeepgramTTS):   # the fallback itself failed: tell the user, keep the call alive
                await self._send({"type": "error", "text": f"Sprachausgabe fehlgeschlagen: {str(e)[:120]}"})
                return
            reason = str(e)[:120]
        self.tts = DeepgramTTS(self.http, self.s)
        self.tts.label += " (Ersatz – ElevenLabs-Fehler)"
        await self._send({"type": "voice", "voice": self.tts.label})
        await self._send({"type": "error", "text": f"ElevenLabs nicht verfügbar ({reason}) – Ersatzstimme spricht weiter."})
        try:
            await self._say(sentence, metrics, previous)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.error("fallback voice failed too: %s", e)
            await self._send({"type": "error", "text": f"Sprachausgabe fehlgeschlagen: {str(e)[:120]}"})

    async def _say(self, sentence: str, metrics: dict | None, previous: str = ""):
        """One sentence: TTS -> tempo -> browser. `metrics` is only passed for the first sentence of a turn."""
        tts_start = time.perf_counter()
        stretcher = TempoStretcher(self.tts.stretch)
        started = False
        self.usage.add_tts(getattr(self.tts, "provider", "elevenlabs"), sentence)   # billed per character, per request
        async for chunk in self.tts.stream(sentence, previous):
            pcm = stretcher.feed(chunk)
            if not pcm:
                continue
            if not started:
                if metrics is not None:
                    await self._hold_until_released(metrics)
                    await self._commit_turn()
                started = True
                await self._send({"type": "agent", "text": sentence, "turn": self.turn_no})
                await self._status("speaking")
                if metrics is not None:
                    await self._report_latency(metrics, tts_start)
            await self._send_audio(pcm)
        tail = stretcher.flush()
        if tail:
            await self._send_audio(tail)

    async def _hold_until_released(self, m: dict):
        """Speculative answer (D35): it was prepared while the founder might still be mid-sentence. The first
        sound waits until the founder has been silent for `hold_s` since the last word. If they speak again
        before that, _stt_loop drops this answer (no sound was played yet) - nobody hears anything.

        D39: the clock alone is not enough - Deepgram reports a new word up to ~1.2 s late, so after 1 s by the
        clock the founder may already be talking again without us knowing. The answer is released only when
        Deepgram itself has processed `hold_s` of audio after the last word without a new one (confirmed
        silence). If its results stall, it is released at the latest HOLD_CONFIRM_MAX_S later (never hang)."""
        start = time.perf_counter()
        check = m.pop("end_check", None)
        if check is not None:   # D46: the founder may only pause between sentences
            try:
                done = await asyncio.wait_for(asyncio.shield(check), END_CHECK_WAIT_S)
            except asyncio.TimeoutError:
                done = True
            tracing.annotate(**{"turn.end_check": "done" if done else "continues"})
            if not done:
                log.info("end check: founder probably continues - holding the answer")
                m["hold_s"] = max(m.get("hold_s", 0.0), self.s.unfinished_silence_s)
        hold = m.get("hold_s", 0.0)
        if not hold:
            return
        quiet_from = m["speech_end"] + hold                      # silence by the clock
        give_up = quiet_from + HOLD_CONFIRM_MAX_S                # Deepgram never confirmed: answer anyway
        while True:
            now = time.perf_counter()
            if now >= quiet_from and self.turns.quiet_after_words() >= hold:
                break
            if now >= give_up:
                log.info("held answer released without Deepgram's confirmation (%.2f s quiet confirmed)",
                         self.turns.quiet_after_words())
                break
            await asyncio.sleep(0.03)                            # check again in 30 ms
        waited = time.perf_counter() - start
        if waited > 0.01:
            m["held"] = waited

    async def _report_latency(self, m: dict, tts_start: float):
        first_audio = time.perf_counter()
        report = {
            "type": "latency",
            "turn": self.turn_no,
            "total": first_audio - m["speech_end"],                  # last word -> first sound
            "endpointing": m["turn_end_seen"] - m["speech_end"],     # waiting for the pause to count
            "llm": m["first_sentence"] - m["llm_start"],             # Claude until first full sentence
            "llm_first_token": m.get("llm_first_token", first_audio) - m["llm_start"],
            "tts": first_audio - tts_start - m.get("held", 0.0),     # voice until first audio (without holding)
            "held": m.get("held", 0.0),                              # unfinished sentence: waited for silence
            "warm_ready": bool(self.warm_task and self.warm_task.done()),
            "turn_end_via": m.get("via", ""),
        }
        self.latencies.append({k: v for k, v in report.items() if k != "type"})
        tracing.annotate(**{f"latency.{k}": v for k, v in report.items()
                            if k in ("total", "endpointing", "llm", "llm_first_token", "tts", "held")})
        log.info("latency turn %d: total %.2fs (pause %.2f via %s, claude %.2f [first token %.2f], voice %.2f, "
                 "held %.2f, warm %s)", self.turn_no, report["total"], report["endpointing"], report["turn_end_via"],
                 report["llm"], report["llm_first_token"], report["tts"], report["held"], report["warm_ready"])
        await self._send(report)

    # ---------- slow path: background analyst ----------
    def _schedule_analysis(self):
        """Runs the analyst after every agent reply. If it is still busy, it runs once more afterwards."""
        if self.analysis_task is not None and not self.analysis_task.done():
            self.analysis_dirty = True
            return
        self.analysis_task = asyncio.create_task(self._run_analysis())

    async def _run_analysis(self):
        while True:
            self.analysis_dirty = False
            snapshot = list(self.messages)
            agent_turns = sum(1 for m in snapshot if m["role"] == "assistant")
            try:
                with tracing.span("analyst", input=f"{agent_turns} agent turns"):
                    update = await analyze(self.claude, self.s, self.interview, snapshot, self.usage)
                    tracing.annotate(output=json.dumps(update, ensure_ascii=False) if update else "")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("analysis failed")
                update = None
            if update:
                self.interview.apply(update, agent_turns)
                await self._send({"type": "state", **self.interview.snapshot()})
                log.info("state: %s", ", ".join(f"{t['id']}={t['status']}/{t['asked']}"
                                                for t in self.interview.snapshot()["topics"]))
                if self.interview.finished and self.finish_task is None:
                    self.finish_task = asyncio.create_task(self._finish_call())
            if not self.analysis_dirty:
                return

    # ---------- end of the call ----------
    async def _finish_call(self):
        """The agent said goodbye: store the result, let the goodbye finish playing, then hang up."""
        await self._stop_listening()
        await self._finalize("completed")
        for _ in range(150):  # max 30 s
            if not self._agent_active():
                break
            await asyncio.sleep(0.2)
        await self._send({"type": "ended"})
        with contextlib.suppress(Exception):
            await self.ws.close()

    async def _finalize(self, reason: str):
        """Exactly once per call: get the structured result (tool call), store the call, show the result."""
        if self.final_task is None:
            self.final_task = asyncio.create_task(self._do_finalize(reason))
        await self.final_task

    async def _do_finalize(self, reason: str):
        await self._status("saving")
        result = None
        if self.turn_no > 0:
            task = self.result_task or asyncio.create_task(self._save_result())
            try:
                result = await asyncio.wait_for(task, timeout=30)
            except Exception:
                log.exception("save_result failed")
        record = {
            "started_at": self.started_at,
            "ended_at": _now(),
            "end_reason": reason,
            "settings": asdict(self.s),
            "transcript": self.transcript,
            "interview": self.interview.snapshot(),
            "result": result,
            "latencies": self.latencies,
            "usage": self._usage_summary(),
        }
        # SQLite is blocking: run it in a worker thread so the event loop (audio, other calls) never waits
        call_id = await asyncio.to_thread(save_call, record)
        log.info("call stored: %s", f"id {call_id}" if call_id else "JSON fallback (database failed)")
        await self._send({"type": "result", "result": result, "call_id": call_id, "cost": record["usage"]["cost_usd"],
                          **self.interview.snapshot()})
        log.info("cost: %s", record["usage"]["cost_usd"])

    async def _save_result(self):
        with tracing.span("save_result", kind="tool", input=f"{len(self.messages)} messages"):
            result = await save_result(self.claude, self.s, self.interview, list(self.messages), self.usage)
            tracing.annotate(output=json.dumps(result, ensure_ascii=False) if result else "")
            return result

    def _usage_summary(self) -> dict:
        self.usage.stt_seconds = self.clock.samples / MIC_SAMPLE_RATE   # all microphone audio sent to Deepgram
        return self.usage.summary()

    # ---------- interruptions ----------
    def _replying(self) -> bool:
        return self.reply_task is not None and not self.reply_task.done()

    def _agent_active(self) -> bool:
        return self._replying() or self.browser_playing

    async def _drop_prepared_reply(self):
        """The founder kept talking after a short pause, before any of our audio was played:
        silently discard the prepared answer; the next turn end answers everything at once.
        If it was only noise and no turn end follows, the watchdog answers."""
        self.reply_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.reply_task
        await self._status("listening")
        log.info("prepared answer dropped - founder kept talking")

    # ---------- watchdog: the call must never stall ----------
    def _watchdog_action(self, now: float) -> str | None:
        """What to do when it is quiet. Pure decision, so it can be tested."""
        if self.final_task is not None or self._replying() or self.browser_playing:
            return None
        quiet = now - self.last_activity
        if self.turns.has_open_words():   # words without any end signal from Deepgram
            return "close_turn" if quiet >= self.s.unfinished_silence_s else None
        if quiet >= WATCHDOG_SILENCE_S and self.turn_no > 0 and self.messages[-1]["role"] == "user":
            return "reply"     # founder spoke last and got no answer
        return None

    async def _watchdog(self):
        while True:
            await asyncio.sleep(0.5)
            now = time.perf_counter()
            action = self._watchdog_action(now)
            if action == "close_turn":
                log.info("watchdog: no end-of-turn signal - closing the turn")
                for ev in self.turns.force_close():
                    await self._on_turn_end(ev)
            elif action == "reply":
                log.info("watchdog: founder is waiting for an answer - replying")
                self.reply_task = asyncio.create_task(
                    self._reply({"turn_end_seen": now, "speech_end": self.last_activity, "via": "watchdog"}))

    async def _interrupt(self):
        """Barge-in: the founder talks while the agent speaks -> stop speaking immediately.
        Also used when a new turn end arrives while an answer is still being prepared or held: then the
        founder heard nothing, and the log says so (reading the Mac log must not suggest a cut-in)."""
        heard = self.browser_playing or (self._replying() and self.reply_audio_started)
        if self._replying():
            self.reply_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.reply_task
        self.browser_playing = False
        await self._send({"type": "interrupt"})
        await self._status("listening")
        log.info("agent interrupted by founder" if heard else
                 "prepared answer dropped - founder kept talking (nothing was played)")

    # ---------- server -> browser ----------
    async def _status(self, state: str):
        if state != self.state:
            self.state = state
            await self._send({"type": "status", "state": state})

    async def _send(self, event: dict):
        async with self.send_lock:  # several tasks send; one at a time on the socket
            with contextlib.suppress(Exception):
                await self.ws.send_text(json.dumps(event, ensure_ascii=False))

    async def _send_audio(self, pcm: bytes):
        self.browser_playing = True
        self.reply_audio_started = True
        async with self.send_lock:
            with contextlib.suppress(Exception):
                await self.ws.send_bytes(pcm)
