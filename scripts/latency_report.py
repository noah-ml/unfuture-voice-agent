"""Per-stage answer latency over stored calls: median, p90, min, max per stage, plus how each turn ended.

Reads the per-turn breakdown that session.py stores with every call (calls.latencies in data/calls.db).
Run after one or more e2e_call.py runs:  .venv\Scripts\python scripts\latency_report.py [--last N]
"""
import argparse
import json
import sqlite3
import statistics
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGES = ("total", "endpointing", "llm", "llm_first_token", "tts", "held")


def quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--last", type=int, default=0, help="only the newest N calls (0 = all)")
    args = ap.parse_args()
    db = sqlite3.connect(ROOT / "data" / "calls.db")
    rows = db.execute("select id, latencies from calls order by id desc" + (f" limit {args.last}" if args.last else ""))
    calls = [(cid, json.loads(lat)) for cid, lat in rows]
    turns = [t for _, lat in calls for t in lat]
    if not turns:
        print("no stored turns")
        return
    print(f"{len(calls)} calls (ids {', '.join(str(c) for c, _ in reversed(calls))}), {len(turns)} answered turns")
    print(f"{'stage':16s} {'median':>7s} {'p90':>6s} {'min':>6s} {'max':>6s}")
    for stage in STAGES:
        xs = [t[stage] for t in turns]
        print(f"{stage:16s} {statistics.median(xs):7.2f} {quantile(xs, 0.9):6.2f} {min(xs):6.2f} {max(xs):6.2f}")
    print(f"under 2 s: {sum(t['total'] < 2 for t in turns)}/{len(turns)}"
          f" | voice connection warm: {sum(t['warm_ready'] for t in turns)}/{len(turns)}")
    for via, n in Counter(t["turn_end_via"] for t in turns).most_common():
        pause = statistics.median(t["endpointing"] for t in turns if t["turn_end_via"] == via)
        print(f"turn end via {via:13s} {n:3d} turns, pause median {pause:.2f} s")


if __name__ == "__main__":
    main()
