"""Before the demo: back up the database, then delete stored test calls. Settings are kept.

Run (Windows):  .venv\\Scripts\\python scripts\\clean_history.py [--keep N]
Run (Mac):      .venv/bin/python scripts/clean_history.py [--keep N]
  --keep N   keep the newest N calls (e.g. a good rehearsal call to show in the history); default 0
The backup lands in data/backups/calls_<date>_<time>.db. Reload the page afterwards.
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import storage  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--keep", type=int, default=0, help="keep the newest N calls")
args = ap.parse_args()

before = len(storage.list_calls())
copy = storage.backup(ROOT / "data" / "backups" / f"calls_{datetime.now():%Y-%m-%d_%H-%M-%S}.db")
deleted = storage.delete_calls(keep_newest=max(0, args.keep))
print(f"Backup: {copy}")
print(f"Calls before: {before}, deleted: {deleted}, left: {len(storage.list_calls())}")
