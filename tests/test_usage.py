import sqlite3
from types import SimpleNamespace

import pytest

from app import storage
from app.usage import UsageMeter


def tokens(i, o, cache_read=None):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_read_input_tokens=cache_read,
                           cache_creation_input_tokens=None)


def test_cost_is_tokens_times_price_per_purpose():
    m = UsageMeter()
    m.add_claude("reply", "claude-haiku-5-5", tokens(1_000_000, 100_000))       # 0.10 + 0.05
    m.add_claude("analyst", "claude-sonnet-5-5", tokens(100_000, 10_000))       # 0.20 + 0.10
    m.add_claude("analyst", "claude-sonnet-5-5", tokens(100_000, 10_000))
    m.stt_seconds = 300                                                         # 5 min * 0.0048
    m.add_tts("elevenlabs", "x" * 2000)                                         # 2k chars * 0.04
    m.add_tts("deepgram", "x" * 1000)                                           # 1k chars * 0.03
    cost = m.cost()
    assert cost["reply"] == pytest.approx(0.15)
    assert cost["analyst"] == pytest.approx(0.60)
    assert cost["stt"] == pytest.approx(0.024)
    assert cost["tts"] == pytest.approx(0.08 + 0.03)
    assert cost["total"] == pytest.approx(0.15 + 0.60 + 0.024 + 0.11)
    assert m.claude["analyst"]["requests"] == 2


def test_cache_tokens_count_as_input_and_missing_usage_is_ignored():
    m = UsageMeter()
    m.add_claude("reply", "claude-haiku-5-5", tokens(100, 10, cache_read=900))
    m.add_claude("reply", "claude-haiku-5-5", None)
    assert (m.claude["reply"]["input"], m.claude["reply"]["requests"]) == (1000, 1)


def test_cost_is_stored_and_old_databases_get_the_new_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "calls.db")
    with sqlite3.connect(storage.DB_PATH) as con:   # a Phase 3 database: calls table without usage/cost_usd
        con.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT NOT NULL,"
                    " end_reason TEXT NOT NULL, startup TEXT, topics_clear INTEGER NOT NULL,"
                    " topics_total INTEGER NOT NULL, avg_latency REAL, max_latency REAL, settings TEXT NOT NULL,"
                    " interview TEXT NOT NULL, result TEXT, latencies TEXT NOT NULL)")
    m = UsageMeter()
    m.add_claude("reply", "claude-haiku-5-5", tokens(10_000, 1_000))
    record = {"started_at": "2026-11-15T10:00:00+01:00", "ended_at": "2026-11-15T10:05:00+01:00",
              "end_reason": "completed", "settings": {}, "transcript": [], "interview": {"topics": []},
              "result": None, "latencies": [], "usage": m.summary()}
    call_id = storage.save_call(record)
    assert storage.list_calls()[0]["cost_usd"] == pytest.approx(0.0015)
    assert storage.get_call(call_id)["usage"]["claude"]["reply"]["input"] == 10_000
