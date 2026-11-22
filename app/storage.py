"""Stores finished calls in SQLite and reads them back for the history view.
Also keeps the settings from the page (table `settings`, Phase 4).

Two places the same SQL can run (D52), chosen by the environment variable STORAGE_BACKEND:
  sqlite (default)  one file, data/calls.db - on the PC and the Mac
  d1                Cloudflare D1 over HTTPS (d1.py) - in the cloud, where the container's disk is wiped on sleep
Every function below builds its SQL statements and hands them to _run(), which sends them to one or the other.

Two tables for calls (D25):
  calls     one row per call. Columns for what the history list shows (time, startup, topics clear,
            average latency); JSON text for the nested parts (result, checklist, settings, latencies).
  messages  one row per transcript line (who, what, when), linked to its call: one call has many messages.

Every _run() is one short transaction: safe to call from any thread, nothing stays locked.
If the database cannot be written, the call is saved as a JSON file instead and imported on the next start (D26).
"""
import json
import logging
import os
import re
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from . import d1
from .config import ROOT

log = logging.getLogger("store")

DB_PATH = ROOT / "data" / "calls.db"
CALLS_DIR = ROOT / "data" / "calls"   # JSON files: Phase 2 calls and the emergency fallback

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id            INTEGER PRIMARY KEY,
    started_at    TEXT NOT NULL,          -- ISO 8601 with time zone, e.g. 2026-11-14T17:09:30+01:00
    ended_at      TEXT NOT NULL,
    end_reason    TEXT NOT NULL,          -- completed | stopped | disconnected
    startup       TEXT,                   -- name of the startup (result, else the analyst's notes)
    topics_clear  INTEGER NOT NULL,       -- how many checklist topics ended as "clear"
    topics_total  INTEGER NOT NULL,
    avg_latency   REAL,                   -- seconds from founder stops speaking to agent audio (mean)
    max_latency   REAL,
    settings      TEXT NOT NULL,          -- JSON
    interview     TEXT NOT NULL,          -- JSON: checklist at the end of the call
    result        TEXT,                   -- JSON: save_result tool output; NULL if the call was too short
    latencies     TEXT NOT NULL,          -- JSON: per-turn latency breakdown
    usage         TEXT,                   -- JSON: tokens, audio seconds, characters (Phase 7)
    cost_usd      REAL                    -- cost of the call in USD (Phase 7)
);
CREATE INDEX IF NOT EXISTS calls_by_start ON calls(started_at);
CREATE TABLE IF NOT EXISTS messages (
    call_id  INTEGER NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
    seq      INTEGER NOT NULL,            -- position in the conversation (0, 1, 2, ...)
    role     TEXT NOT NULL,               -- agent | founder
    text     TEXT NOT NULL,
    at       TEXT NOT NULL,               -- when it was said (ISO 8601)
    PRIMARY KEY (call_id, seq)
);
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,              -- "user": the settings from the page (Phase 4)
    value  TEXT NOT NULL                  -- JSON
);
"""


# Columns added after the table first existed. CREATE TABLE IF NOT EXISTS does not change an existing table,
# so a database from an older version (e.g. on the Mac) gets them added here - a tiny schema migration.
MIGRATIONS = [("calls", "usage", "TEXT"), ("calls", "cost_usd", "REAL")]


def _migrate(con: sqlite3.Connection):
    for table, column, kind in MIGRATIONS:
        existing = {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}  # names are constants
        if column not in existing:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            log.info("database: added column %s.%s", table, column)


DB_ERRORS = (sqlite3.Error, d1.D1Error)   # what a failed database call can raise, whichever backend


def backend() -> str:
    """Where the data lives: "sqlite" (file) or "d1" (Cloudflare). Read on every call, so tests can switch it."""
    return os.environ.get("STORAGE_BACKEND", "sqlite").strip().lower()


@contextmanager
def _db():
    """Open the SQLite file (create file + tables if needed) and run one transaction:
    commit if the block succeeds, roll back if it raises. Always closes the connection."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH)) as con:
        con.row_factory = sqlite3.Row            # rows behave like dicts: row["startup"]
        con.execute("PRAGMA foreign_keys = ON")  # needed for ON DELETE CASCADE
        con.executescript(SCHEMA)
        _migrate(con)
        with con:
            yield con


def _run(statements: list[tuple[str, tuple]]) -> list[dict]:
    """Run SQL statements in order as ONE transaction (all or nothing).
    Returns one {"rows": [dicts], "changes": n, "last_row_id": id} per statement - same shape for both backends."""
    if backend() == "d1":
        _d1_schema()
        return d1.run(statements)
    with _db() as con:
        out = []
        for sql, params in statements:
            cur = con.execute(sql, params)
            rows = [dict(r) for r in cur.fetchall()] if cur.description else []
            out.append({"rows": rows, "changes": cur.rowcount, "last_row_id": cur.lastrowid})
        return out


_d1_ready = False


def _d1_schema():
    """Create the tables in D1 once per server process (an HTTPS round trip each time would be wasted)."""
    global _d1_ready
    if _d1_ready:
        return
    plain = re.sub(r"--[^\n]*", "", SCHEMA)   # comments may contain ";" - strip them, then split into statements
    d1.run([(sql.strip(), ()) for sql in plain.split(";") if sql.strip()])
    for table, column, kind in MIGRATIONS:
        existing = {row["name"] for row in d1.run([(f"PRAGMA table_info({table})", ())])[0]["rows"]}
        if column not in existing:
            d1.run([(f"ALTER TABLE {table} ADD COLUMN {column} {kind}", ())])
            log.info("database: added column %s.%s", table, column)
    _d1_ready = True


# ---------- write ----------
def save_call(record: dict) -> int | None:
    """Store one finished call. Returns its id, or None if it had to go to the JSON fallback."""
    try:
        return _run(_insert_statements(record))[0]["last_row_id"]
    except DB_ERRORS:
        log.exception("database write failed - saving the call as JSON instead")
        _write_json(record)
        return None


def _insert_statements(record: dict) -> list[tuple[str, tuple]]:
    """The SQL for one call: the call row, then one row per transcript line.
    The messages find their call via (SELECT MAX(id) FROM calls): inside the same transaction that is the row
    just inserted. That way all statements go to D1 in ONE request, without first asking for the new id."""
    result = record.get("result")
    interview = record["interview"]
    topics = interview.get("topics", [])
    totals = [t["total"] for t in record.get("latencies", []) if t.get("total") is not None]
    startup = (result or {}).get("startup") or interview.get("facts", {}).get("startup") or None
    usage = record.get("usage")
    call = (
        "INSERT INTO calls (started_at, ended_at, end_reason, startup, topics_clear, topics_total,"
        " avg_latency, max_latency, settings, interview, result, latencies, usage, cost_usd)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (record["started_at"], record["ended_at"], record["end_reason"], startup,
         sum(t["status"] == "clear" for t in topics), len(topics),
         sum(totals) / len(totals) if totals else None, max(totals) if totals else None,
         _json(record["settings"]), _json(interview),
         _json(result) if result is not None else None, _json(record.get("latencies", [])),
         _json(usage) if usage else None, usage["cost_usd"]["total"] if usage else None))
    messages = [("INSERT INTO messages (call_id, seq, role, text, at)"
                 " VALUES ((SELECT MAX(id) FROM calls), ?, ?, ?, ?)", (i, m["role"], m["text"], m["at"]))
                for i, m in enumerate(record["transcript"])]
    return [call, *messages]


def delete_call(call_id: int) -> bool:
    """Remove a call and its messages. False if there was no such call.
    Messages are deleted explicitly (not only via ON DELETE CASCADE) so it works the same in D1."""
    done = _run([("DELETE FROM messages WHERE call_id = ?", (call_id,)),
                 ("DELETE FROM calls WHERE id = ?", (call_id,))])
    return done[1]["changes"] > 0


# ---------- read ----------
def list_calls() -> list[dict]:
    """All calls, newest first, with just what the history list shows (no transcript)."""
    return _run([(
        "SELECT id, started_at, ended_at, end_reason, startup, topics_clear, topics_total,"
        " avg_latency, max_latency, cost_usd,"
        " (SELECT COUNT(*) FROM messages m WHERE m.call_id = calls.id) AS messages"
        " FROM calls ORDER BY started_at DESC, id DESC", ())])[0]["rows"]


def get_call(call_id: int) -> dict | None:
    """One call in the same shape save_call received it (plus its id), or None."""
    found, messages = _run([("SELECT * FROM calls WHERE id = ?", (call_id,)),
                            ("SELECT role, text, at FROM messages WHERE call_id = ? ORDER BY seq", (call_id,))])
    if not found["rows"]:
        return None
    call = dict(found["rows"][0])
    for key in ("settings", "interview", "result", "latencies", "usage"):
        call[key] = json.loads(call[key]) if call[key] is not None else None
    call["transcript"] = messages["rows"]
    return call


def cost_since(since_iso: str) -> float:
    """Total cost in USD of the calls that started at or after `since_iso` (for the daily budget, D52).
    julianday() turns both times into one number, so different time zones (+01:00 vs +00:00) compare correctly."""
    rows = _run([("SELECT COALESCE(SUM(cost_usd), 0) AS total FROM calls WHERE julianday(started_at) >= julianday(?)",
                  (since_iso,))])[0]["rows"]
    return float(rows[0]["total"] or 0)


def delete_calls(keep_newest: int = 0) -> int:
    """Delete all calls except the newest `keep_newest` (their messages go too). Returns how many were deleted."""
    keep = "SELECT id FROM calls ORDER BY started_at DESC, id DESC LIMIT ?"
    done = _run([(f"DELETE FROM messages WHERE call_id NOT IN ({keep})", (keep_newest,)),
                 (f"DELETE FROM calls WHERE id NOT IN ({keep})", (keep_newest,))])
    return done[1]["changes"]


def backup(target: Path) -> Path:
    """Copy the whole database to `target` (SQLite's own backup: consistent even while the server runs)."""
    if backend() == "d1":
        raise RuntimeError("D1 backup: npx wrangler d1 export <database> --remote --output=backup.sql")
    target.parent.mkdir(parents=True, exist_ok=True)
    with _db():   # make sure the database and its tables exist
        pass
    with closing(sqlite3.connect(DB_PATH)) as source, closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
    return target


# ---------- settings (Phase 4) ----------
def load_settings(key: str = "user") -> dict | None:
    """The stored settings, or None if they were never saved."""
    rows = _run([("SELECT value FROM settings WHERE key = ?", (key,))])[0]["rows"]
    return json.loads(rows[0]["value"]) if rows else None


def save_settings(value: dict, key: str = "user"):
    # one row per key: insert, or replace the existing one
    _run([("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, _json(value)))])


# ---------- JSON files: Phase 2 calls + emergency fallback ----------
def import_json_calls() -> int:
    """Move calls stored as JSON files (Phase 2, or the fallback) into the database. Runs at server start.
    Imported files go to data/calls/imported/ so they are never imported twice."""
    files = sorted(CALLS_DIR.glob("*.json")) if CALLS_DIR.exists() else []
    done = CALLS_DIR / "imported"
    count = 0
    for path in files:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            exists = _run([("SELECT 1 FROM calls WHERE started_at = ?", (record["started_at"],))])[0]["rows"]
            if not exists:
                _run(_insert_statements(record))
                count += 1
        except (OSError, ValueError, KeyError, *DB_ERRORS):
            log.exception("could not import %s - left in place", path.name)
            continue
        done.mkdir(exist_ok=True)
        shutil.move(str(path), str(done / path.name))
    return count


def _write_json(record: dict) -> Path:
    CALLS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = record["started_at"].replace(":", "-").replace("T", "_")[:19]
    path = CALLS_DIR / f"{stamp}.json"
    path.write_text(_json(record, indent=2), encoding="utf-8")
    return path


def _json(value, indent=None) -> str:
    return json.dumps(value, ensure_ascii=False, indent=indent)
