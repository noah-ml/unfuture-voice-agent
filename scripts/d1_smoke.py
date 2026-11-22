"""Check the REAL Cloudflare D1 database before deploying (D52): tables, write, read back, cost sum, delete.

The tests use a fake D1. This script talks to the real one once, to catch what a fake cannot know
(token permissions, wrong ids, how the API treats numbers and empty values).

    set D1_ACCOUNT_ID, D1_DATABASE_ID, D1_API_TOKEN in .env (or the shell), then:
    .venv\\Scripts\\python scripts\\d1_smoke.py

It stores one test call and deletes it again; nothing else in the database is touched.
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["STORAGE_BACKEND"] = "d1"

from app import d1, storage  # noqa: E402  (after the environment is set)

if not d1.configured():
    sys.exit("Missing D1_ACCOUNT_ID, D1_DATABASE_ID or D1_API_TOKEN (in .env or the shell).")

record = {
    "started_at": "2000-01-01T00:00:00+00:00",        # far in the past: never counts toward the budget
    "ended_at": "2000-01-01T00:01:00+00:00",
    "end_reason": "smoke-test",
    "settings": {"agent_name": "Mila", "umlaut": "Zürich"},
    "transcript": [{"role": "agent", "text": "Hallo – Test", "at": "2000-01-01T00:00:01+00:00"},
                   {"role": "founder", "text": "Grüezi", "at": "2000-01-01T00:00:02+00:00"}],
    "interview": {"topics": [{"id": "team", "status": "clear"}]},
    "result": None,                                    # NULL value
    "latencies": [{"turn": 1, "total": 1.5}],          # float
    "usage": {"cost_usd": {"total": 0.123}},
}

t0 = time.perf_counter()
storage.list_calls()                                   # creates the tables on first use
print(f"1. connected, tables ready ({time.perf_counter() - t0:.2f} s)")
call_id = storage.save_call(record)
if call_id is None:
    sys.exit("2. write FAILED - see the error above (token needs 'D1 Edit' permission)")
print(f"2. test call stored, id {call_id}")
back = storage.get_call(call_id)
problems = [k for k in ("settings", "transcript", "interview", "result", "latencies", "usage") if back[k] != record[k]]
problems += [] if back["topics_clear"] == 1 and abs(back["avg_latency"] - 1.5) < 1e-9 else ["numbers"]
print("3. read back:", "identical" if not problems else f"DIFFERENT in {problems}")
since = storage.cost_since("1999-12-31T23:00:00+00:00") - storage.cost_since("2000-01-01T00:00:01+00:00")
print(f"4. cost sum sees the call: {abs(since - 0.123) < 1e-9}")
t1 = time.perf_counter()
storage.list_calls()
print(f"5. one read takes {time.perf_counter() - t1:.2f} s from here")
print("6. test call deleted:", storage.delete_call(call_id))
sys.exit(1 if problems else 0)
