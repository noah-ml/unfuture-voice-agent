"""A/B: Claude time to first token and first sentence for Mila's replies, as built vs with prompt caching.

Replays the founder turns of the stored calls (data/calls.db) through app.llm.stream_sentences:
  A  as built: system = RULES + briefing, no cache_control
  B  cached:   system = RULES (cache_control), history with cache_control on the last founder turn,
               briefing moved into a mid-conversation system message after it
  floor        a 5-token request on the same client: the per-request floor no prompt change can beat
A and B alternate first on every turn, so drift hits both. Quality of B's replies is not checked.

Run:  .venv\Scripts\python scripts\probe_prompt_cache.py [--last N]   (a few cents for 3 calls)
"""
import argparse
import asyncio
import json
import sqlite3
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anthropic import AsyncAnthropic  # noqa: E402

from app.config import Settings  # noqa: E402
from app.interview import Interview  # noqa: E402
from app.llm import stream_sentences  # noqa: E402
from app.prompts import CALL_STARTED, system_prompt  # noqa: E402

OUT = ROOT / "scripts" / "results"
claude = AsyncAnthropic()


def stored_calls(last: int):
    db = sqlite3.connect(ROOT / "data" / "calls.db")
    ids = [cid for (cid,) in db.execute("select id from calls order by id desc" + (f" limit {last}" if last else ""))]
    for cid in reversed(ids):
        messages = [{"role": "user", "content": CALL_STARTED}]
        for role, text in db.execute("select role, text from messages where call_id=? order by seq", (cid,)):
            role = "assistant" if role == "agent" else "user"
            if messages[-1]["role"] == role:
                messages[-1]["content"] += " " + text
            else:
                messages.append({"role": role, "content": text})
        yield cid, messages


async def reply(system, messages) -> dict:
    metrics, usage, first_sentence = {}, {}, None

    def on_usage(_model, u):
        usage.update(input=u.input_tokens, cache_read=u.cache_read_input_tokens or 0)

    async for _ in stream_sentences(claude, Settings(), system, messages, metrics, on_usage=on_usage):
        if first_sentence is None:
            first_sentence = time.perf_counter() - metrics["llm_start"]
    return dict(ttft=metrics["llm_first_token"] - metrics["llm_start"], first_sentence=first_sentence, **usage)


async def floor() -> float:
    t0 = time.perf_counter()
    async with claude.messages.stream(model="claude-haiku-5-5", max_tokens=5, thinking={"type": "disabled"},
                                      messages=[{"role": "user", "content": "Sag Hallo."}]) as stream:
        async for _ in stream.text_stream:
            return time.perf_counter() - t0


def arms(history: list[dict], briefing: str) -> dict:
    s = Settings()
    cached = [dict(m) for m in history]
    cached[-1] = {"role": "user", "content": [{"type": "text", "text": history[-1]["content"],
                                               "cache_control": {"type": "ephemeral"}}]}
    return {
        "A": (system_prompt(s, briefing), history),
        "B": ([{"type": "text", "text": system_prompt(s, ""), "cache_control": {"type": "ephemeral"}}],
              cached + [{"role": "system", "content": briefing}]),
    }


async def main(last: int):
    rows = []
    await floor()
    for cid, messages in stored_calls(last):
        interview, turn = Interview(), 0
        for i, msg in enumerate(messages):
            if i == 0 or msg["role"] != "user":
                continue
            turn += 1
            pair = arms(messages[: i + 1], interview.briefing(turn))
            for name in ("A", "B") if turn % 2 else ("B", "A"):
                try:
                    rows.append(dict(call=cid, turn=turn, arm=name, **await reply(*pair[name])))
                except Exception as e:  # noqa: BLE001 - count it, keep measuring
                    rows.append(dict(call=cid, turn=turn, arm=name, error=f"{type(e).__name__}: {e}"[:200]))
            rows.append(dict(call=cid, turn=turn, arm="floor", ttft=await floor()))
            print(f"call {cid} turn {turn:2d}: " + "  ".join(
                f"{r['arm']} {r.get('ttft', float('nan')):.2f}s" for r in rows[-3:]), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"probe_prompt_cache_{time.strftime('%Y-%m-%d_%H%M')}.json"
    path.write_text(json.dumps(rows, indent=1))
    for arm in ("A", "B", "floor"):
        ok = [r for r in rows if r["arm"] == arm and "error" not in r]
        line = (f"{arm:5s} n={len(ok)} errors={sum(1 for r in rows if r['arm'] == arm) - len(ok)}"
                f" ttft median {statistics.median(r['ttft'] for r in ok):.3f}s")
        if arm != "floor":
            line += (f" | first sentence median {statistics.median(r['first_sentence'] for r in ok):.3f}s"
                     f" | input tokens median {statistics.median(r['input'] for r in ok):.0f}"
                     f" | cache read median {statistics.median(r['cache_read'] for r in ok):.0f}")
        print(line)
    pairs = {}
    for r in rows:
        if r["arm"] in ("A", "B") and "error" not in r:
            pairs.setdefault((r["call"], r["turn"]), {})[r["arm"]] = r
    diffs = [p["A"]["ttft"] - p["B"]["ttft"] for p in pairs.values() if len(p) == 2]
    print(f"paired A-B ttft: n={len(diffs)} median {statistics.median(diffs):+.3f}s, "
          f"B faster in {sum(d > 0 for d in diffs)}/{len(diffs)}  ->  {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--last", type=int, default=0, help="only the newest N stored calls (0 = all)")
    asyncio.run(main(ap.parse_args().last))
