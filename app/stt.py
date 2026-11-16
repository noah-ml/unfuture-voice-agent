"""The ear: streaming speech-to-text with Deepgram + detecting when the founder has finished a turn."""
import json
from dataclasses import dataclass
from urllib.parse import urlencode

import aiohttp

from .config import DEEPGRAM_API_KEY, MIC_SAMPLE_RATE, Settings


@dataclass
class TurnEvent:
    kind: str                 # "interim" (live text), "turn_end" (founder finished), "speech_started" (voice again)
    text: str
    speech_end: float = 0.0   # audio time (s since stream start) of the last spoken word
    via: str = ""             # which signal ended the turn: "speech_final", "utterance_end" or "watchdog"
    complete: bool = True     # ends with . ? ! - if not, the founder may only be pausing mid-sentence (D35)


class TurnAssembler:
    """Turns Deepgram's message stream into "live text" and "turn finished" events.

    Deepgram sends three kinds of results:
      - interim (is_final=false): a first guess, still changing -> only for the live transcript
      - final (is_final=true): this piece of text won't change any more -> collect it
      - final + speech_final=true: a pause was detected (endpointing) -> the turn is over
    UtteranceEnd is the backup signal: sometimes speech_final never comes (e.g. background noise);
    then UtteranceEnd (based on word timings) closes the turn.

    Every pause ends a turn - also after an unfinished sentence ("... bringe Erfahrung in"), marked
    complete=False. The session then prepares the answer right away but only lets it speak after a longer
    silence (D35): people often pause to think mid-sentence, and if they go on talking the prepared
    answer is dropped. (Before D35, unfinished sentences were not closed at all until 3 s of silence -
    the answer then only started being prepared after those 3 s: more than 4 s in total.)

    One founder turn stays one message (D36): the pieces are kept until the session commits the turn
    (= the agent starts speaking its answer). If the founder goes on talking before that, the new words
    extend the same turn and the next turn_end carries the whole text.
    """

    def __init__(self):
        self.parts: list[str] = []
        self.covered = 0           # how many of `parts` the last turn_end already contained
        self.interim = ""          # latest not-yet-final text (Deepgram may still change it)
        self.last_word_end = 0.0   # audio time where the last FINAL word ended (for the latency measurement)
        self.heard_until = 0.0     # audio time where the last recognised word ended (interim or final)
        self.processed_until = 0.0 # audio time up to which Deepgram has processed (start + duration of a result)

    def feed(self, msg: dict) -> list[TurnEvent]:
        kind = msg.get("type")
        if kind == "SpeechStarted":  # voice activity detection: fast (~0.2 s), but no words yet
            return [TurnEvent("speech_started", "", msg.get("timestamp", 0.0))]
        if kind == "UtteranceEnd":
            return self._close(msg.get("last_word_end") or self.last_word_end, "utterance_end")
        if kind != "Results":
            return []
        alt = msg["channel"]["alternatives"][0]
        text = alt.get("transcript", "").strip()
        words = alt.get("words") or []
        if words:
            self.heard_until = max(self.heard_until, words[-1]["end"])
        self.processed_until = max(self.processed_until, msg.get("start", 0.0) + msg.get("duration", 0.0))
        if not msg.get("is_final") and not msg.get("from_finalize"):
            self.interim = text
            return [TurnEvent("interim", " ".join(self.parts + [text]))] if text else []
        self.interim = ""
        if text:
            self.parts.append(text)   # after a turn_end: the founder goes on, the turn is extended
            if words:
                self.last_word_end = words[-1]["end"]
        if msg.get("from_finalize") and self.parts:      # answer to our Finalize request (D37)
            return self._close(self.last_word_end, "finalize")
        if msg.get("speech_final") and self.parts:
            return self._close(self.last_word_end, "speech_final")
        return [TurnEvent("interim", " ".join(self.parts))] if text else []

    def finished_sentence(self) -> bool:
        return bool(self.parts) and self.parts[-1].endswith((".", "?", "!", "…"))

    def quiet_after_words(self) -> float:
        """Seconds of audio Deepgram has processed after the last recognised word - a pause by the
        speech recogniser's own judgement, independent of room noise (D37)."""
        return self.processed_until - self.heard_until

    def has_pending_speech(self) -> bool:
        """Something was said that no turn_end covers yet - final pieces or live text."""
        return self.has_open_words() or bool(self.interim)

    def has_open_words(self) -> bool:
        """Words that no turn_end covers yet (the watchdog closes them if Deepgram sends no end signal)."""
        return len(self.parts) > self.covered

    def commit(self):
        """The agent answers the turn: start a fresh one. Words that came after the turn_end are kept."""
        self.parts, self.covered = self.parts[self.covered:], 0

    def force_close(self) -> list[TurnEvent]:
        """Used by the session's watchdog when Deepgram never sent an end-of-turn signal. The watchdog only saw
        no new results for a while - Deepgram's results can come ~1.2 s apart while the founder is still
        talking. So the turn counts as "not surely finished", even after . ? !: the answer is prepared, but
        speaks only once Deepgram confirms the silence (D39)."""
        return self._close(self.last_word_end, "watchdog", complete=False)

    def _close(self, speech_end: float, via: str, complete: bool | None = None) -> list[TurnEvent]:
        if not self.has_open_words():      # nothing new since the last turn_end (e.g. UtteranceEnd after speech_final)
            return []
        if complete is None:
            complete = self.finished_sentence()
        self.covered = len(self.parts)
        return [TurnEvent("turn_end", " ".join(self.parts), speech_end, via, complete)]


class DeepgramSTT:
    """One WebSocket to Deepgram per call: we push audio in, Deepgram pushes JSON results back."""

    URL = "wss://api.deepgram.com/v1/listen"

    def __init__(self, http: aiohttp.ClientSession, settings: Settings):
        self.http = http
        self.settings = settings
        self.ws: aiohttp.ClientWebSocketResponse | None = None

    async def connect(self):
        params = {
            "model": "nova-3",
            "language": self.settings.language,
            "encoding": "linear16",
            "sample_rate": MIC_SAMPLE_RATE,
            "channels": 1,
            "interim_results": "true",     # live text while speaking
            # no smart_format: for German it turned "achthunderttausend" into "8000000 0 0";
            # numbers as words are easy for Claude to read
            "punctuate": "true",           # . ? ! are needed by the turn guard
            "endpointing": self.settings.endpointing_ms,
            "utterance_end_ms": self.settings.utterance_end_ms,
            "vad_events": "true",
        }
        self.ws = await self.http.ws_connect(f"{self.URL}?{urlencode(params)}",
                                             headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"},
                                             heartbeat=20)

    async def finalize(self):
        """Ask Deepgram to process its buffered audio now and send the final text (Results with from_finalize).
        Not guaranteed to answer if there is hardly any audio; the connection stays open."""
        if self.ws is not None and not self.ws.closed:
            await self.ws.send_str(json.dumps({"type": "Finalize"}))

    async def send_audio(self, pcm: bytes):
        if self.ws is not None and not self.ws.closed:
            await self.ws.send_bytes(pcm)

    async def messages(self):
        """Yields every JSON message Deepgram sends until the connection closes."""
        async for msg in self.ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                yield json.loads(msg.data)
            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                break

    async def close(self):
        if self.ws is not None and not self.ws.closed:
            try:
                await self.ws.send_str(json.dumps({"type": "CloseStream"}))
            finally:
                await self.ws.close()
