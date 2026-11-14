"""Phase 0: can the Elara voice speak a little faster?

1) Deepgram's own `speed` parameter  -> rejected for German Aura-2 voices (HTTP 400)
2) WSOLA time-stretching (audiotsm)  -> faster, same pitch; saves WAV samples for a listening test

Run:  .venv\\Scripts\\python scripts\\tempo_test.py
"""
import asyncio
import os
import wave
from pathlib import Path

import aiohttp
import numpy as np
from audiotsm import wsola
from audiotsm.io.array import ArrayReader, ArrayWriter
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "scripts" / "results"
load_dotenv(ROOT / ".env")

TEXT = ("Das klingt spannend. Wie viele Pilotkunden haben Sie aktuell, "
        "und zahlen die schon etwas für die Software?")
URL = "https://api.deepgram.com/v1/speak?model=aura-2-elara-de&encoding=linear16&sample_rate=24000&container=none"
SAMPLE_RATE = 24000
CHUNK = 4800  # 200 ms of audio, roughly what arrives per network chunk


async def synthesize(session, url):
    async with session.post(url, headers={"Authorization": f"Token {os.environ['DEEPGRAM_API_KEY']}"},
                            json={"text": TEXT}) as r:
        return r.status, await r.read()


def stretch(pcm: bytes, speed: float) -> bytes:
    """Speed up 16-bit mono PCM without changing pitch, fed chunk by chunk like in the live pipeline."""
    audio = (np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0).reshape(1, -1)
    tsm = wsola(channels=1, speed=speed)
    writer = ArrayWriter(channels=1)
    for i in range(0, audio.shape[1], CHUNK):
        reader = ArrayReader(audio[:, i:i + CHUNK])
        while not reader.empty:
            tsm.read_from(reader)
            tsm.write_to(writer)
    finished = False
    while not finished:  # the last samples come out over several calls
        _, finished = tsm.flush_to(writer)
    return (np.clip(writer.data[0], -1, 1) * 32767).astype(np.int16).tobytes()


def save_wav(path: Path, pcm: bytes):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with aiohttp.ClientSession() as session:
        status, body = await synthesize(session, URL + "&speed=1.1")
        print(f"1) Deepgram speed=1.1 -> HTTP {status}: {body[:120]!r}")
        status, pcm = await synthesize(session, URL)
    print(f"2) normal: {len(pcm) / 2 / SAMPLE_RATE:.2f}s audio")
    for speed in (1.08, 1.12, 1.16):
        fast = stretch(pcm, speed)
        save_wav(OUT / f"sample_elara_x{speed}.wav", fast)
        print(f"   x{speed}: {len(fast) / 2 / SAMPLE_RATE:.2f}s audio")
    print(f"Samples saved in {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
