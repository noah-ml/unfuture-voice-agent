"""Stores finished calls. Phase 2: one JSON file per call in data/calls/ (Phase 3 moves this to SQLite)."""
import json
from pathlib import Path

from .config import ROOT

CALLS_DIR = ROOT / "data" / "calls"


def save_call(record: dict) -> Path:
    CALLS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = record["started_at"].replace(":", "-").replace("T", "_")[:19]
    path = CALLS_DIR / f"{stamp}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
