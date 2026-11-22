import json
import sqlite3

import pytest

from app import d1, storage
from fake_d1 import use_fake_d1


@pytest.fixture(autouse=True, params=["sqlite", "d1"])
def temp_storage(tmp_path, monkeypatch, request):
    """Every test gets its own empty database and JSON folder - and runs twice: SQLite file and D1 (faked, D52)."""
    monkeypatch.delenv("STORAGE_BACKEND", raising=False)
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "calls.db")
    monkeypatch.setattr(storage, "CALLS_DIR", tmp_path / "calls")
    if request.param == "d1":
        return use_fake_d1(monkeypatch, tmp_path)
    return None


def count(table):
    return storage._run([(f"SELECT COUNT(*) AS n FROM {table}", ())])[0]["rows"][0]["n"]


def record(started="2026-11-14T17:09:30+01:00", startup="Greenloop", result=True):
    return {
        "started_at": started,
        "ended_at": started.replace("17:09:30", "17:10:44"),
        "end_reason": "stopped",
        "settings": {"agent_name": "Mila", "language": "de"},
        "transcript": [
            {"role": "agent", "text": "Hallo, ich bin Mila. Was macht Ihr Startup?", "at": started},
            {"role": "founder", "text": "Wir sind Greenloop aus Zürich.", "at": started},
            {"role": "agent", "text": "Wer ist im Team?", "at": started},
        ],
        "interview": {"topics": [{"id": "team", "status": "clear"}, {"id": "traction", "status": "vague"},
                                 {"id": "round", "status": "open"}],
                      "facts": {"startup": "Green Loop (notes)", "sector": "", "stage": ""}},
        "result": {"startup": startup, "open_points": ["Runde: nicht genannt"]} if result else None,
        "latencies": [{"turn": 1, "total": 1.5}, {"turn": 2, "total": 2.5}],
    }


def test_saved_call_comes_back_unchanged():
    rec = record()
    call_id = storage.save_call(rec)
    back = storage.get_call(call_id)
    for key in ("started_at", "ended_at", "end_reason", "settings", "transcript", "interview", "result", "latencies"):
        assert back[key] == rec[key], key
    assert back["id"] == call_id


def test_list_is_newest_first_with_summary_columns():
    storage.save_call(record(started="2026-11-14T15:00:00+01:00", startup="Alt"))
    storage.save_call(record(started="2026-11-14T17:09:30+01:00", startup="Neu"))
    calls = storage.list_calls()
    assert [c["startup"] for c in calls] == ["Neu", "Alt"]
    newest = calls[0]
    assert (newest["topics_clear"], newest["topics_total"], newest["messages"]) == (1, 3, 3)
    assert newest["avg_latency"] == pytest.approx(2.0) and newest["max_latency"] == pytest.approx(2.5)
    assert "transcript" not in newest  # the list stays small; the transcript comes with get_call


def test_call_without_result_uses_the_analysts_startup_name():
    call_id = storage.save_call(record(result=False))
    assert storage.get_call(call_id)["result"] is None
    assert storage.list_calls()[0]["startup"] == "Green Loop (notes)"


def test_delete_removes_call_and_its_messages():
    call_id = storage.save_call(record())
    assert storage.delete_call(call_id)
    assert storage.get_call(call_id) is None
    assert not storage.delete_call(call_id)
    assert count("messages") == 0


def test_json_calls_are_imported_once_and_moved():
    storage.CALLS_DIR.mkdir()
    (storage.CALLS_DIR / "2026-11-14_17-09-30.json").write_text(json.dumps(record()), encoding="utf-8")
    (storage.CALLS_DIR / "broken.json").write_text("{not json", encoding="utf-8")
    assert storage.import_json_calls() == 1
    assert storage.import_json_calls() == 0                      # second start: nothing new
    assert (storage.CALLS_DIR / "imported" / "2026-11-14_17-09-30.json").exists()
    assert (storage.CALLS_DIR / "broken.json").exists()           # unreadable file stays for inspection
    assert len(storage.list_calls()) == 1


def test_database_failure_falls_back_to_json_and_is_imported_later(monkeypatch, temp_storage):
    real = storage._insert_statements
    if temp_storage is None:                                     # SQLite: the disk fails
        def broken(rec):
            raise sqlite3.OperationalError("disk I/O error")
        monkeypatch.setattr(storage, "_insert_statements", broken)
    else:                                                        # D1: Cloudflare answers 500
        storage.list_calls()                                     # (tables exist already)
        temp_storage.fail_next = [500]
    assert storage.save_call(record()) is None                   # call is not lost ...
    assert len(list(storage.CALLS_DIR.glob("*.json"))) == 1      # ... it is a JSON file now
    monkeypatch.setattr(storage, "_insert_statements", real)
    assert storage.import_json_calls() == 1                      # next server start picks it up
    assert storage.list_calls()[0]["startup"] == "Greenloop"


def test_clean_history_keeps_the_newest_and_backs_up_first(tmp_path, temp_storage):
    if temp_storage is not None:
        with pytest.raises(RuntimeError, match="wrangler d1 export"):   # D1 has its own export command
            storage.backup(tmp_path / "x.db")
        return
    for hour in ("10", "11", "12"):
        storage.save_call(record(started=f"2026-11-14T{hour}:09:30+01:00", startup=f"S{hour}"))
    copy = storage.backup(tmp_path / "backups" / "copy.db")
    assert storage.delete_calls(keep_newest=1) == 2
    assert [c["startup"] for c in storage.list_calls()] == ["S12"]
    with sqlite3.connect(copy) as con:                       # the backup still has all three
        assert con.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 3


def test_cost_since_sums_calls_across_time_zones():
    def costed(started, cost):
        rec = record(started=started)
        rec["usage"] = {"cost_usd": {"total": cost}}
        return rec
    storage.save_call(costed("2026-11-22T00:30:00+01:00", 0.25))   # = 21.11. 23:30 UTC -> before
    storage.save_call(costed("2026-11-22T01:30:00+01:00", 0.30))   # = 22.11. 00:30 UTC -> counts
    storage.save_call(costed("2026-11-22T09:00:00+00:00", 0.20))   # counts
    assert storage.cost_since("2026-11-22T00:00:00+00:00") == pytest.approx(0.50)
    assert storage.cost_since("2026-11-23T00:00:00+00:00") == 0


def test_d1_reads_are_retried_but_writes_are_not(temp_storage):
    if temp_storage is None:
        pytest.skip("D1 only")
    storage.list_calls()                                  # tables exist
    temp_storage.fail_next = [500, 503]                   # two outages, third try works
    assert storage.list_calls() == []
    temp_storage.fail_next = [500]                        # a write gets one try: a retry could store it twice
    with pytest.raises(d1.D1Error):
        storage.save_settings({"x": 1})
    temp_storage.fail_next = [400]                        # 400 = our SQL is wrong: retrying would not help
    with pytest.raises(d1.D1Error, match="HTTP 400"):
        storage.list_calls()
