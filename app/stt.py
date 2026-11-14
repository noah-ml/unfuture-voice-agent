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
    via: str = ""             # which signal ended the turn: "speech_final" or "utterance_end"


class TurnAssembler:
    """Turns Deepgram's message stream into "live text" and "turn finished" events.

    Deepgram sends three kinds of results:
      - interim (is_final=false): a first guess, still changing -> only for the live transcript
      - final (is_final=true): this piece of text won't change any more -> collect it
      - final + speech_final=true: a pause was detected (endpointing) -> the turn is over
    UtteranceEnd is the backup signal: sometimes speech_final never comes (e.g. background noise);
    then UtteranceEnd (based on word timings) closes the turn.

    Guard against cutting people off: a pause after an unfinished sentence ("... bringe Erfahrung in")
    is not trusted - neither speech_final nor UtteranceEnd closes it. The session's watchdog closes it
    after a longer silence (3 s), because people often pause to think in the middle of a sentence.
    """

    def __init__(self):
        self.parts: list[str] = []
        self.last_word_end = 0.0

    def feed(self, msg: dict) -> list[TurnEvent]:
        kind = msg.get("type")
        if kind == "SpeechStarted":  # voice activity detection: fast (~0.2 s), but no words yet
            return [TurnEvent("speech_started", "", msg.get("timestamp", 0.0))]
        if kind == "UtteranceEnd":
            if not self.finished_sentence():
                return []          # unfinished sentence: the watchdog decides after a longer silence
            return self._close(msg.get("last_word_end") or self.last_word_end, "utterance_end")
        if kind != "Results":
            return []
        alt = msg["channel"]["alternatives"][0]
        text = alt.get("transcript", "").strip()
        if not msg.get("is_final"):
            return [TurnEvent("interim", " ".join(self.parts + [text]))] if text else []
        if text:
            self.parts.append(text)
            words = alt.get("words") or []
            if words:
                self.last_word_end = words[-1]["end"]
        if msg.get("speech_final") and self.finished_sentence():
            return self._close(self.last_word_end, "speech_final")
        return [TurnEvent("interim", " ".join(self.parts))] if text else []

    def finished_sentence(self) -> bool:
        return bool(self.parts) and self.parts[-1].endswith((".", "?", "!", "…"))

    def force_close(self) -> list[TurnEvent]:
        """Used by the session's watchdog when Deepgram never sent an end-of-turn signal."""
        return self._close(self.last_word_end, "watchdog")

    def _close(self, speech_end: float, via: str) -> list[TurnEvent]:
        if not self.parts:
            return []
        text, self.parts = " ".join(self.parts), []
        return [TurnEvent("turn_end", text, speech_end, via)]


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
