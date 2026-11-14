"""One call: connects the browser, the ear (STT), the brain (Claude) and the mouth (TTS).

Browser  --audio-->  Deepgram STT  --turn finished-->  Claude  --sentences-->  TTS  --audio-->  Browser
"""
import asyncio
import contextlib
import json
import logging
import time
from collections import deque

import aiohttp
from anthropic import AsyncAnthropic
from fastapi import WebSocket

from .config import MIC_SAMPLE_RATE, Settings
from .llm import stream_sentences
from .prompts import CALL_STARTED, greeting, system_prompt
from .stt import DeepgramSTT, TurnAssembler, TurnEvent
from .tts import TempoStretcher, make_tts

log = logging.getLogger("call")

BARGE_IN_WORDS = 2  # founder must say at least this many words to interrupt the agent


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
        self.messages: list[dict] = [{"role": "user", "content": CALL_STARTED}]
        self.send_lock = asyncio.Lock()
        self.reply_task: asyncio.Task | None = None
        self.warm_task: asyncio.Task | None = None
        self.browser_playing = False
        self.turn_no = 0
        self.state = ""

    # ---------- lifecycle ----------
    async def run(self):
        await self.ws.accept()
        stt_task = None
        try:
            if not await self._wait_for_start():
                return
            await self.stt.connect()
            stt_task = asyncio.create_task(self._stt_loop())
            prewarm = asyncio.create_task(self._prewarm_claude())  # noqa: F841 - runs in the background
            self.reply_task = asyncio.create_task(self._speak(_fixed([greeting(self.s)])))
            await self._browser_loop()
        except Exception:
            log.exception("call failed")
            with contextlib.suppress(Exception):
                await self._send({"type": "error", "text": "Interner Fehler – bitte Gespräch neu starten."})
        finally:
            for task in (self.reply_task, stt_task):
                if task:
                    task.cancel()
            await self.stt.close()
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
                if event.get("type") == "stop":
                    await self._send({"type": "ended"})
                    return
                if event.get("type") == "playback_idle":   # browser finished playing all audio
                    self.browser_playing = False
                    if not self._replying():
                        await self._status("listening")

    # ---------- Deepgram -> server ----------
    async def _stt_loop(self):
        try:
            async for msg in self.stt.messages():
                for ev in self.turns.feed(msg):
                    if ev.kind == "interim":
                        await self._send({"type": "user_interim", "text": ev.text})
                        if self._agent_active() and len(ev.text.split()) >= BARGE_IN_WORDS:
                            await self._interrupt()
                    else:
                        await self._on_turn_end(ev)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("speech recognition failed")
        await self._send({"type": "error", "text": "Spracherkennung getrennt – bitte Gespräch neu starten."})

    async def _on_turn_end(self, ev: TurnEvent):
        metrics = {"turn_end_seen": time.perf_counter(), "speech_end": self.clock.wall_time(ev.speech_end),
                   "via": ev.via}
        self.warm_task = asyncio.create_task(self.tts.warm_up())  # runs while Claude thinks
        if self._agent_active():
            await self._interrupt()
        self.turn_no += 1
        self.messages.append({"role": "user", "content": ev.text})
        await self._send({"type": "user_final", "text": ev.text, "turn": self.turn_no})
        log.info("founder: %s", ev.text)
        self.reply_task = asyncio.create_task(self._reply(metrics))

    # ---------- reply: brain -> mouth ----------
    async def _reply(self, metrics: dict):
        await self._status("thinking")
        sentences = stream_sentences(self.claude, self.s, system_prompt(self.s), list(self.messages), metrics)
        await self._speak(sentences, metrics)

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
                await self._say(item, metrics if not spoken else None, spoken[-1] if spoken else "")
                spoken.append(item)
            await self._send({"type": "agent_done", "turn": self.turn_no})
            if not self.browser_playing:
                await self._status("listening")
        finally:
            producer.cancel()
            if spoken:  # keep what was actually said in the history, also when interrupted
                self.messages.append({"role": "assistant", "content": " ".join(spoken)})

    async def _say(self, sentence: str, metrics: dict | None, previous: str = ""):
        """One sentence: TTS -> tempo -> browser. `metrics` is only passed for the first sentence of a turn."""
        tts_start = time.perf_counter()
        stretcher = TempoStretcher(self.tts.stretch)
        started = False
        async for chunk in self.tts.stream(sentence, previous):
            pcm = stretcher.feed(chunk)
            if not pcm:
                continue
            if not started:
                started = True
                await self._send({"type": "agent", "text": sentence, "turn": self.turn_no})
                await self._status("speaking")
                if metrics is not None:
                    await self._report_latency(metrics, tts_start)
            await self._send_audio(pcm)
        tail = stretcher.flush()
        if tail:
            await self._send_audio(tail)

    async def _report_latency(self, m: dict, tts_start: float):
        first_audio = time.perf_counter()
        report = {
            "type": "latency",
            "turn": self.turn_no,
            "total": first_audio - m["speech_end"],                  # last word -> first sound
            "endpointing": m["turn_end_seen"] - m["speech_end"],     # waiting for the pause to count
            "llm": m["first_sentence"] - m["llm_start"],             # Claude until first full sentence
            "llm_first_token": m.get("llm_first_token", first_audio) - m["llm_start"],
            "tts": first_audio - tts_start,                          # voice until first audio
            "warm_ready": bool(self.warm_task and self.warm_task.done()),
            "turn_end_via": m.get("via", ""),
        }
        log.info("latency turn %d: total %.2fs (pause %.2f, claude %.2f [first token %.2f], voice %.2f, warm %s)",
                 self.turn_no, report["total"], report["endpointing"], report["llm"], report["llm_first_token"],
                 report["tts"], report["warm_ready"])
        await self._send(report)

    # ---------- interruptions ----------
    def _replying(self) -> bool:
        return self.reply_task is not None and not self.reply_task.done()

    def _agent_active(self) -> bool:
        return self._replying() or self.browser_playing

    async def _interrupt(self):
        """Barge-in: the founder talks while the agent speaks -> stop speaking immediately."""
        if self._replying():
            self.reply_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.reply_task
        self.browser_playing = False
        await self._send({"type": "interrupt"})
        await self._status("listening")
        log.info("agent interrupted by founder")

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
        async with self.send_lock:
            with contextlib.suppress(Exception):
                await self.ws.send_bytes(pcm)

