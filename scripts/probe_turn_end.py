"""A/B: how long after the founder's last word the speech recogniser reports the end of the turn.

Founder answers from the stored calls (data/calls.db) are voiced with Deepgram TTS at 16 kHz (as in e2e_call.py)
and streamed in real time (50 ms pieces, 3 s of trailing silence) to two recognisers, alternating which goes first.
  --compare region  nova-3 with the app's exact listen parameters (patience "fast") on api.deepgram.com vs
                    api.eu.deepgram.com; also prints whether both return the same transcript
  --compare flux    nova-3 vs Flux (flux-general-multi), both on the EU endpoint; the word-end time for Flux comes
                    from nova-3's word timings of the same audio (Flux reports no per-word times)
Lag = first end-of-turn signal that arrives after the founder's last word - wall-clock time of that word's end.
Early = end-of-turn signals that arrive before the last word (at a pause mid-answer): the app prepares a reply there
and drops it when the founder goes on, so they cost Claude calls, not latency - unless the reply is already playing.

Run:  .venv\Scripts\python scripts\probe_turn_end.py --compare region [--n 12]   (about 1 cent per utterance)
"""
import argparse
import asyncio
import json
import sqlite3
import statistics
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import aiohttp  # noqa: E402

from app.config import DEEPGRAM_API_KEY, Settings  # noqa: E402
from app.user_settings import PATIENCE  # noqa: E402

OUT = ROOT / "scripts" / "results"
HEADERS = {"Authorization": f"Token {DEEPGRAM_API_KEY}"}
PIECE = 1600   # bytes = 50 ms at 16 kHz
_fast = Settings(**PATIENCE["fast"])
NOVA = {"model": "nova-3", "language": "de", "encoding": "linear16", "sample_rate": 16000, "channels": 1,
        "interim_results": "true", "punctuate": "true", "endpointing": _fast.endpointing_ms,
        "utterance_end_ms": _fast.utterance_end_ms, "vad_events": "true"}
FLUX = {"model": "flux-general-multi", "encoding": "linear16", "sample_rate": 16000}
ARMS = {
    "region": {"US": ("api.deepgram.com", "/v1/listen", NOVA), "EU": ("api.eu.deepgram.com", "/v1/listen", NOVA)},
    "flux": {"nova-3": ("api.eu.deepgram.com", "/v1/listen", NOVA),
             "flux": ("api.eu.deepgram.com", "/v2/listen", FLUX)},
}


def founder_answers(n: int) -> list[str]:
    db = sqlite3.connect(ROOT / "data" / "calls.db")
    texts = [t for (t,) in db.execute("select text from messages where role='founder' order by call_id, seq")]
    texts = [t for t in texts if 8 <= len(t.split()) <= 45]
    return texts[::max(1, len(texts) // n)][:n]


async def voice(http: aiohttp.ClientSession, text: str) -> bytes:
    url = ("https://api.deepgram.com/v1/speak?model=aura-2-julius-de&encoding=linear16"
           "&sample_rate=16000&container=none")
    async with http.post(url, headers=HEADERS, json={"text": text}) as r:
        r.raise_for_status()
        return await r.read()


async def stream(http: aiohttp.ClientSession, host: str, path: str, params: dict, audio: bytes):
    """Returns (t0, events): t0 = when audio second 0 was sent, events = (arrival, message) pairs."""
    ws = await http.ws_connect(f"wss://{host}{path}?{urlencode(params)}", headers=HEADERS)
    audio = bytes(PIECE * 10) + audio + bytes(PIECE * 60)
    events, t0 = [], time.perf_counter()

    async def send():
        due = t0
        for i in range(0, len(audio), PIECE):
            await ws.send_bytes(audio[i:i + PIECE])
            due += PIECE / 2 / 16000
            await asyncio.sleep(max(0.0, due - time.perf_counter()))
        await ws.send_str(json.dumps({"type": "CloseStream"}))

    async def receive():
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                break
            events.append((time.perf_counter(), json.loads(msg.data)))

    try:
        await asyncio.wait_for(asyncio.gather(send(), receive()), 40)
    except asyncio.TimeoutError:
        pass
    await ws.close()
    return t0 + 0.5, events   # the 0.5 s lead-in of silence


def read_nova(t0: float, events: list) -> dict:
    last_end, ends, text = 0.0, [], []
    for at, e in events:
        if e.get("type") == "Results":
            alt = e["channel"]["alternatives"][0]
            if alt.get("words"):
                last_end = max(last_end, alt["words"][-1]["end"])
            if e.get("is_final") and alt["transcript"]:
                text.append(alt["transcript"])
            if e.get("speech_final") and last_end:
                ends.append(at)
        elif e.get("type") == "UtteranceEnd" and last_end:
            ends.append(at)
    return dict(last_end=last_end - 0.5, ends=ends, t0=t0, text=" ".join(text))


def read_flux(t0: float, events: list) -> dict:
    ends = [(at, e.get("transcript", "")) for at, e in events if e.get("event") == "EndOfTurn"]
    return dict(ends=[at for at, _ in ends], t0=t0, text=" ".join(tr for _, tr in ends))


def score(seen: dict, word_end: float) -> dict:
    last_word_at = seen["t0"] + word_end
    after = [at for at in seen["ends"] if at > last_word_at]
    return dict(lag=round(after[0] - last_word_at, 3) if after else None,
                early=sum(at <= last_word_at for at in seen["ends"]))


async def main(compare: str, n: int):
    arms, rows = ARMS[compare], []
    async with aiohttp.ClientSession() as http:
        for i, text in enumerate(founder_answers(n)):
            audio = await voice(http, text)
            seen = {}
            for name in (list(arms) if i % 2 == 0 else list(reversed(arms))):
                host, path, params = arms[name]
                t0, events = await stream(http, host, path, params, audio)
                seen[name] = read_flux(t0, events) if params is FLUX else read_nova(t0, events)
            nova_end = next(v["last_end"] for v in seen.values() if "last_end" in v)
            row = dict(i=i, words=len(text.split()))
            for name, v in seen.items():
                row[name], row[f"{name}_early"] = score(v, v.get("last_end", nova_end)).values()
                row[f"{name}_text"] = v["text"]
            rows.append(row)
            print(f"{i:2d} ({row['words']:2d} words): " + "  ".join(
                f"{a} {row[a]} (early {row[a + '_early']})" for a in arms), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"probe_turn_end_{compare}_{time.strftime('%Y-%m-%d_%H%M')}.json"
    path.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    a, b = list(arms)
    for name in arms:
        lags = [r[name] for r in rows if r[name] is not None]
        print(f"{name:7s} turn end after the last word {len(lags)}/{len(rows)} | median {statistics.median(lags):.3f}s"
              f" | min {min(lags):.3f} max {max(lags):.3f} | early signals {sum(r[name + '_early'] for r in rows)}"
              f" in {sum(r[name + '_early'] > 0 for r in rows)} answers")
    diffs = [r[a] - r[b] for r in rows if r[a] is not None and r[b] is not None]
    print(f"paired {a}-{b}: n={len(diffs)} median {statistics.median(diffs):+.3f}s,"
          f" {b} faster in {sum(d > 0 for d in diffs)}/{len(diffs)}")
    print(f"identical transcripts: {sum(r[f'{a}_text'] == r[f'{b}_text'] for r in rows)}/{len(rows)}  ->  {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--compare", choices=list(ARMS), required=True)
    ap.add_argument("--n", type=int, default=12, help="number of founder answers")
    args = ap.parse_args()
    asyncio.run(main(args.compare, args.n))
