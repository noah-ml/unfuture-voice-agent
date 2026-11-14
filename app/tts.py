"""The mouth: text-to-speech providers behind one interface + WSOLA tempo (D4, D10).

Every provider streams 16-bit mono PCM at TTS_SAMPLE_RATE, so the rest of the app doesn't care
which provider is active.
"""
from urllib.parse import urlencode

import aiohttp
import numpy as np
from audiotsm import wsola
from audiotsm.io.array import ArrayReader, ArrayWriter

from .config import DEEPGRAM_API_KEY, TTS_SAMPLE_RATE, Settings


class DeepgramTTS:
    URL = "https://api.deepgram.com/v1/speak"

    def __init__(self, http: aiohttp.ClientSession, settings: Settings):
        self.http = http
        self.settings = settings

    async def warm_up(self):
        """Deepgram closes idle connections after ~2 s; a new one costs ~0.35 s (TLS handshake).
        A free request while Claude is thinking opens a fresh connection that the TTS request then reuses."""
        try:
            async with self.http.get("https://api.deepgram.com/v1/projects",
                                     headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"}) as r:
                await r.read()
        except aiohttp.ClientError:
            pass

    async def stream(self, text: str):
        """Yields audio pieces as soon as Deepgram sends them."""
        params = {"model": self.settings.tts_voice, "encoding": "linear16",
                  "sample_rate": TTS_SAMPLE_RATE, "container": "none"}
        async with self.http.post(f"{self.URL}?{urlencode(params)}",
                                  headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"},
                                  json={"text": text}) as r:
            if r.status != 200:
                raise RuntimeError(f"Deepgram TTS HTTP {r.status}: {(await r.text())[:200]}")
            async for chunk in r.content.iter_any():
                yield chunk


def make_tts(http: aiohttp.ClientSession, settings: Settings):
    if settings.tts_provider == "deepgram":
        return DeepgramTTS(http, settings)
    raise ValueError(f"Unknown TTS provider: {settings.tts_provider}")  # ElevenLabs follows in Phase 4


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
