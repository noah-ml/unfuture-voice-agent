"""The mouth: text-to-speech providers behind one interface + WSOLA tempo (D4, D10).

Every provider streams 16-bit mono PCM at TTS_SAMPLE_RATE and offers the same three things:
  stream(text, previous)  -> audio pieces as they arrive
  warm_up()               -> open a fresh connection while Claude is thinking
  stretch                 -> how much the session still has to speed up the audio itself (1.0 = nothing)
so the rest of the app doesn't care which provider is active.
"""
import logging
from urllib.parse import urlencode

import aiohttp
import numpy as np
from audiotsm import wsola
from audiotsm.io.array import ArrayReader, ArrayWriter

from .config import DEEPGRAM_API_KEY, ELEVENLABS_API_KEY, TTS_SAMPLE_RATE, Settings

log = logging.getLogger("tts")


async def _touch(http: aiohttp.ClientSession, url: str, headers: dict):
    """Free request that only opens a connection; the next real request reuses it."""
    try:
        async with http.get(url, headers=headers) as r:
            await r.read()
    except aiohttp.ClientError:
        pass


class DeepgramTTS:
    URL = "https://api.deepgram.com/v1/speak"
    provider = "deepgram"     # for the cost per call (usage.py)

    def __init__(self, http: aiohttp.ClientSession, settings: Settings):
        self.http = http
        self.settings = settings
        self.stretch = settings.tts_speed  # German Aura-2 voices have no speed parameter -> WSOLA
        self.label = f"Deepgram {settings.deepgram_voice}"   # shown in the page footer

    async def warm_up(self):
        """Deepgram closes idle connections after ~2 s; a new one costs ~0.35 s (TLS handshake)."""
        await _touch(self.http, "https://api.deepgram.com/v1/projects",
                     {"Authorization": f"Token {DEEPGRAM_API_KEY}"})

    async def stream(self, text: str, previous: str = ""):
        params = {"model": self.settings.deepgram_voice, "encoding": "linear16",
                  "sample_rate": TTS_SAMPLE_RATE, "container": "none"}
        async with self.http.post(f"{self.URL}?{urlencode(params)}",
                                  headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"},
                                  json={"text": text}) as r:
            if r.status != 200:
                raise RuntimeError(f"Deepgram TTS HTTP {r.status}: {(await r.text())[:200]}")
            async for chunk in r.content.iter_any():
                yield chunk


class ElevenLabsTTS:
    BASE = "https://api.elevenlabs.io"
    provider = "elevenlabs"

    def __init__(self, http: aiohttp.ClientSession, settings: Settings):
        self.http = http
        self.settings = settings
        self.stretch = 1.0  # ElevenLabs applies the speed itself (voice_settings.speed)
        name = {"MGG5Irb57ATHvyIeTEYo": "Maya", "hpp4J3VqNfWAUOO0d1Us": "Bella"}.get(settings.elevenlabs_voice, "")
        self.label = f"ElevenLabs {name} {settings.elevenlabs_model}".replace("  ", " ")

    def body(self, text: str, previous: str = "") -> dict:
        voice_settings = {"stability": 0.5, "similarity_boost": 0.75}
        if not self.settings.elevenlabs_model.startswith("eleven_v4"):  # v4 ignores speed (tested: same length)
            voice_settings["speed"] = self.settings.tts_speed
        body = {"text": text, "model_id": self.settings.elevenlabs_model, "voice_settings": voice_settings}
        if self.settings.elevenlabs_model != "eleven_multilingual_v2":  # that model rejects language_code
            body["language_code"] = self.settings.language
        if previous:
            body["previous_text"] = previous  # keeps intonation consistent across sentence-by-sentence requests
        return body

    async def warm_up(self):
        await _touch(self.http, f"{self.BASE}/v1/models", {"xi-api-key": ELEVENLABS_API_KEY})

    async def stream(self, text: str, previous: str = ""):
        url = (f"{self.BASE}/v1/text-to-speech/{self.settings.elevenlabs_voice}/stream"
               f"?output_format=pcm_{TTS_SAMPLE_RATE}")
        async with self.http.post(url, headers={"xi-api-key": ELEVENLABS_API_KEY},
                                  json=self.body(text, previous)) as r:
            if r.status != 200:
                detail = (await r.text())[:200]
                try:
                    detail = (await r.json())["detail"]["message"]   # e.g. "Invalid API key"
                except Exception:  # noqa: BLE001 - keep the raw text if it is not the usual JSON
                    pass
                raise RuntimeError(f"ElevenLabs HTTP {r.status}: {detail}")
            async for chunk in r.content.iter_any():
                yield chunk


def make_tts(http: aiohttp.ClientSession, settings: Settings):
    if settings.tts_provider == "elevenlabs":
        if ELEVENLABS_API_KEY and settings.elevenlabs_voice:
            return ElevenLabsTTS(http, settings)
        log.warning("ElevenLabs key or voice missing - falling back to Deepgram")
        tts = DeepgramTTS(http, settings)
        tts.label += " (Ersatz – ElevenLabs-Key fehlt in .env)"
        return tts
    return DeepgramTTS(http, settings)


class TempoStretcher:
    """Speeds speech up without raising the pitch (WSOLA), fed piece by piece while audio streams in.

    Network pieces can split a 16-bit sample in half, so an odd leftover byte is kept for the next piece.
    """

    def __init__(self, speed: float):
        self.speed = speed
        self.tsm = wsola(channels=1, speed=speed) if speed != 1.0 else None
        self.leftover = b""

    def feed(self, pcm: bytes) -> bytes:
        pcm = self.leftover + pcm
        cut = len(pcm) - (len(pcm) % 2)
        pcm, self.leftover = pcm[:cut], pcm[cut:]
        if self.tsm is None or not pcm:
            return pcm
        samples = (np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0).reshape(1, -1)
        reader, writer = ArrayReader(samples), ArrayWriter(channels=1)
        while not reader.empty:
            self.tsm.read_from(reader)
            self.tsm.write_to(writer)
        return _to_pcm(writer)

    def flush(self) -> bytes:
        if self.tsm is None:
            return b""
        # WSOLA only outputs whole blocks and drops the last ~70 ms. Feeding 100 ms of silence first
        # means only silence gets dropped, never the end of the last word.
        out = self.feed(bytes(2 * TTS_SAMPLE_RATE // 10))
        writer = ArrayWriter(channels=1)
        finished = False
        while not finished:  # the last samples come out over several calls
            _, finished = self.tsm.flush_to(writer)
        return out + _to_pcm(writer)


def _to_pcm(writer: ArrayWriter) -> bytes:
    data = writer.data
    if data.shape[1] == 0:
        return b""
    return (np.clip(data[0], -1.0, 1.0) * 32767).astype(np.int16).tobytes()
