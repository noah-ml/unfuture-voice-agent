"""Phase 0: measure latency of the candidate LLM configs and TTS voices.

LLM:  time to first text token and to the first complete sentence
      (the first sentence is what we send to TTS, so it drives perceived latency).
TTS:  time to first audio byte (TTFB) + saves one WAV sample per voice for a listening test.

Run:  .venv\\Scripts\\python scripts\\bench_latency.py
"""
import asyncio
import json
import os
import re
import statistics
import time
import wave
from pathlib import Path

import aiohttp
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "scripts" / "results"
load_dotenv(ROOT / ".env")

RUNS = 5

SYSTEM = (
    "Du bist Mila, eine freundliche Analystin bei einem Startup-Investor. Du führst ein Erstgespräch "
    "mit einem Gründer. Ziel: ein belastbares Bild zu Team, Produkt und Entwicklungsstand, Traktion, "
    "Markt und Wettbewerb, Finanzierungsbedarf und geplanter Runde. Du sprichst – deine Antwort wird "
    "vorgelesen. Antworte deshalb in höchstens zwei kurzen Sätzen und stelle genau eine Frage. "
    "Keine Aufzählungen, kein Markdown."
)
HISTORY = [
    {"role": "user", "content": "(Gespräch beginnt)"},
    {"role": "assistant", "content": "Hallo, ich bin Mila. Erzählen Sie mir doch kurz, was Ihr Startup macht."},
    {"role": "user", "content": (
        "Ja, hallo. Also wir sind Greenloop aus Zürich, wir machen eine Software für Kantinen, "
        "die Lebensmittelabfälle mit einer Kamera über der Abfalltonne misst und dann Vorschläge macht, "
        "wie man weniger einkauft. Wir sind zu dritt und haben gerade die ersten Pilotkunden."
    )},
]

LLM_CONFIGS = [
    ("opus-5-5 effort=low", dict(model="claude-opus-5-5", output_config={"effort": "low"})),
    ("sonnet-5-5 effort=low", dict(model="claude-sonnet-5-5", output_config={"effort": "low"})),
    ("sonnet-5-5 thinking off (between_tools)", dict(model="claude-sonnet-5-5", output_config={"effort": "low"},
                                                     thinking={"type": "between_tools"})),
    ("haiku-5-5 effort=low", dict(model="claude-haiku-5-5", output_config={"effort": "low"})),
    ("haiku-5-5 thinking off", dict(model="claude-haiku-5-5", output_config={"effort": "low"},
                                    thinking={"type": "disabled"})),
]

SENTENCE_END = re.compile(r"[.!?…](\s|$)")

TTS_TEXT = ("Das klingt spannend. Wie viele Pilotkunden haben Sie aktuell, "
            "und zahlen die schon etwas für die Software?")
TTS_CONFIGS = [
    ("deepgram aura-2-julius-de",
     "https://api.deepgram.com/v1/speak?model=aura-2-julius-de&encoding=linear16&sample_rate=24000&container=none"),
    ("deepgram aura-2-elara-de",
     "https://api.deepgram.com/v1/speak?model=aura-2-elara-de&encoding=linear16&sample_rate=24000&container=none"),
    ("deepgram flux-tobias-de",
     "https://api.deepgram.com/v2/speak?model=flux-tobias-de&encoding=linear16&sample_rate=24000&container=none"),
    ("deepgram flux-verena-de",
     "https://api.deepgram.com/v2/speak?model=flux-verena-de&encoding=linear16&sample_rate=24000&container=none"),
]


async def one_llm_run(client, params):
    t0 = time.perf_counter()
    t_first = t_sentence = None
    text = ""
    async with client.messages.stream(max_tokens=2000, system=SYSTEM, messages=HISTORY, **params) as stream:
        async for chunk in stream.text_stream:
            now = time.perf_counter()
            if t_first is None:
                t_first = now - t0
            text += chunk
            if t_sentence is None and SENTENCE_END.search(text):
                t_sentence = now - t0
        final = await stream.get_final_message()
    t_total = time.perf_counter() - t0
    return dict(first_token=t_first, first_sentence=t_sentence or t_total, total=t_total,
                text=text.strip(), out_tokens=final.usage.output_tokens, stop=final.stop_reason)


async def bench_llm():
    client = AsyncAnthropic()
    results = {}
    for name, params in LLM_CONFIGS:
        try:
            await one_llm_run(client, params)  # warm-up (connection + routing)
            runs = [await one_llm_run(client, params) for _ in range(RUNS)]
        except Exception as e:  # noqa: BLE001 - report and continue with the next config
            print(f"{name:42s} ERROR {type(e).__name__}: {e}")
            continue
        med = {k: statistics.median(r[k] for r in runs) for k in ("first_token", "first_sentence", "total")}
        results[name] = dict(median=med, runs=runs)
        print(f"{name:42s} first token {med['first_token']:.2f}s | first sentence {med['first_sentence']:.2f}s "
              f"| complete {med['total']:.2f}s | out tokens {statistics.median(r['out_tokens'] for r in runs):.0f}")
        print(f"{'':42s} e.g.: {runs[0]['text'][:160]}")
    return results


async def one_tts_run(session, url, key):
    t0 = time.perf_counter()
    t_first = None
    audio = bytearray()
    async with session.post(url, headers={"Authorization": f"Token {key}"}, json={"text": TTS_TEXT}) as r:
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status}: {(await r.text())[:300]}")
        async for chunk in r.content.iter_any():
            if t_first is None:
                t_first = time.perf_counter() - t0
            audio.extend(chunk)
    return dict(ttfb=t_first, total=time.perf_counter() - t0, audio=bytes(audio))


async def bench_tts():
    key = os.environ["DEEPGRAM_API_KEY"]
    results = {}
    async with aiohttp.ClientSession() as session:
        for name, url in TTS_CONFIGS:
            try:
                await one_tts_run(session, url, key)  # warm-up (TLS handshake)
                runs = [await one_tts_run(session, url, key) for _ in range(RUNS)]
            except Exception as e:  # noqa: BLE001
                print(f"{name:30s} ERROR {e}")
                continue
            med_ttfb = statistics.median(r["ttfb"] for r in runs)
            med_total = statistics.median(r["total"] for r in runs)
            seconds_audio = len(runs[0]["audio"]) / 2 / 24000
            results[name] = dict(ttfb=med_ttfb, total=med_total, audio_seconds=seconds_audio)
            print(f"{name:30s} first audio {med_ttfb:.2f}s | complete {med_total:.2f}s | audio length {seconds_audio:.1f}s")
            wav_path = OUT / f"sample_{name.split()[-1]}.wav"
            with wave.open(str(wav_path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(24000)
                w.writeframes(runs[0]["audio"])
    return results


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"== LLM ({RUNS} runs each, median) ==")
    llm = await bench_llm()
    print(f"\n== TTS ({RUNS} runs each, median) ==")
    tts = await bench_tts()
    stamp = time.strftime("%Y-%m-%d_%H%M")
    (OUT / f"bench_{stamp}.json").write_text(json.dumps(dict(llm=llm, tts=tts), ensure_ascii=False, indent=2,
                                                        default=lambda o: None), encoding="utf-8")
    print(f"\nSaved results + WAV samples in {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
