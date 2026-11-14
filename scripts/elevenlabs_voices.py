"""ElevenLabs listening test: one German test sentence per voice and model + time to first audio.

Uses the voices in your ElevenLabs account ("My Voices"). Voices you added from the Voice Library are
preferred; if there are none, the first premade voices are used.
Costs: about 150 characters per sample (voices x models samples).

Run:  .venv\\Scripts\\python scripts\\elevenlabs_voices.py            (all your added voices)
      .venv\\Scripts\\python scripts\\elevenlabs_voices.py <voice_id>  (only these voices)
"""
import asyncio
import os
import re
import statistics
import sys
import time
import wave
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "scripts" / "results" / "elevenlabs"
load_dotenv(ROOT / ".env")
KEY = os.environ.get("ELEVENLABS_API_KEY", "")
BASE = "https://api.elevenlabs.io"

TEXT = ("Das klingt spannend, danke. Sie wollen also 800.000 Franken bis Ende März aufnehmen. "
        "Wofür genau würden Sie das Geld einsetzen?")
MODELS = ["eleven_flash_v2_5", "eleven_v4_turbo"]
SPEED = 1.16
MAX_VOICES = 5


async def list_voices(http):
    async with http.get(f"{BASE}/v1/voices", headers={"xi-api-key": KEY}) as r:
        if r.status != 200:
            raise SystemExit(f"Could not list voices: HTTP {r.status} {(await r.text())[:300]}")
        return (await r.json())["voices"]


async def synthesize(http, voice_id, model):
    body = {"text": TEXT, "model_id": model, "language_code": "de",
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "speed": SPEED}}
    t0 = time.perf_counter()
    first = None
    audio = bytearray()
    async with http.post(f"{BASE}/v1/text-to-speech/{voice_id}/stream?output_format=pcm_24000",
                         headers={"xi-api-key": KEY}, json=body) as r:
        if r.status != 200:
            return None, f"HTTP {r.status}: {(await r.text())[:200]}"
        async for chunk in r.content.iter_any():
            first = first or time.perf_counter() - t0
            audio.extend(chunk)
    return (first, bytes(audio)), None


def save(path: Path, pcm: bytes):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(pcm[: len(pcm) - len(pcm) % 2])


async def main():
    if not KEY:
        raise SystemExit("ELEVENLABS_API_KEY is missing in .env")
    OUT.mkdir(parents=True, exist_ok=True)
    async with aiohttp.ClientSession() as http:
        voices = await list_voices(http)
        if len(sys.argv) > 1:
            chosen = [v for v in voices if v["voice_id"] in sys.argv[1:]]
        else:
            chosen = [v for v in voices if v.get("category") != "premade"] or voices
        chosen = chosen[:MAX_VOICES]
        print(f"{len(voices)} voices in the account, testing {len(chosen)}:\n")
        await synthesize(http, chosen[0]["voice_id"], MODELS[0])  # warm-up: connection + voice
        firsts = {m: [] for m in MODELS}
        for v in chosen:
            name = re.sub(r"[^A-Za-z0-9]+", "_", v["name"]).strip("_")
            labels = ", ".join(f"{k}: {val}" for k, val in (v.get("labels") or {}).items())
            print(f"{v['name']}  [{v['voice_id']}]  {labels}")
            for model in MODELS:
                result, error = await synthesize(http, v["voice_id"], model)
                if error:
                    print(f"   {model:20s} ERROR {error}")
                    continue
                first, pcm = result
                firsts[model].append(first)
                save(OUT / f"{name}__{model}.wav", pcm)
                print(f"   {model:20s} first audio {first:.2f}s, {len(pcm) / 48000:.1f}s audio")
        print("\nMedian time to first audio:")
        for model, values in firsts.items():
            if values:
                print(f"   {model:20s} {statistics.median(values):.2f}s ({len(values)} samples)")
        print(f"\nSamples: {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
