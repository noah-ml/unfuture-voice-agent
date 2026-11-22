"""Password gate, cost limits and health check for the deployed app (D53)."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import auth, limits, storage
from app.main import app


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.delenv("STORAGE_BACKEND", raising=False)
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "calls.db")
    monkeypatch.setattr(storage, "CALLS_DIR", tmp_path / "calls")
    for name in ("APP_PASSWORD", "SESSION_SECRET", "MAX_CONCURRENT_CALLS", "DAILY_BUDGET_USD", "MAX_CALL_MINUTES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(auth, "_failures", {})


@pytest.fixture
def gate_on(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "geheim")
    monkeypatch.setenv("SESSION_SECRET", "s" * 64)


def client():
    return TestClient(app, follow_redirects=False)   # no "with": the lifespan (API clients) is not needed here


# ---------- tokens ----------
def test_token_is_valid_until_it_expires(gate_on):
    token = auth.new_token(now=1_000_000)
    assert auth.valid(token, now=1_000_000)
    assert not auth.valid(token, now=1_000_000 + auth.SESSION_DAYS * 86400 + 1)


def test_forged_or_changed_tokens_are_rejected(gate_on, monkeypatch):
    token = auth.new_token()
    expires, signature = token.split(".")
    assert not auth.valid(f"{int(expires) + 999}.{signature}")    # longer expiry, old signature
    assert not auth.valid("garbage") and not auth.valid(None) and not auth.valid("")
    monkeypatch.setenv("APP_PASSWORD", "neu")                     # password changed -> everybody logged out
    assert not auth.valid(token)
    monkeypatch.setenv("APP_PASSWORD", "geheim")
    monkeypatch.setenv("SESSION_SECRET", "t" * 64)                # different server secret -> invalid
    assert not auth.valid(token)


def test_gate_off_without_password():
    assert not auth.enabled() and auth.valid(None)
    assert not auth.check_password("")                            # empty password never matches


def test_five_wrong_passwords_block_the_address_for_a_while():
    for i in range(auth.MAX_FAILURES):
        assert not auth.blocked("1.2.3.4", now=100 + i)
        auth.record_failure("1.2.3.4", now=100 + i)
    assert auth.blocked("1.2.3.4", now=110)
    assert not auth.blocked("5.6.7.8", now=110)                   # other visitors are not affected
    assert not auth.blocked("1.2.3.4", now=110 + auth.FAILURE_WINDOW_S)


@pytest.mark.parametrize("headers,ok", [
    ({"host": "mila.example.dev", "origin": "https://mila.example.dev"}, True),
    ({"host": "container", "x-forwarded-host": "mila.example.dev", "origin": "https://mila.example.dev"}, True),
    ({"host": "mila.example.dev", "origin": "https://evil.example"}, False),
    ({"host": "mila.example.dev"}, True),                         # no Origin: not a browser
])
def test_websocket_origin_check(headers, ok):
    assert auth.same_origin(headers) is ok


# ---------- the gate in the running app ----------
def test_everything_but_login_and_health_needs_a_session(gate_on):
    c = client()
    assert c.get("/").headers["location"] == "/login"
    assert c.get("/static/index.html").status_code == 303
    assert c.get("/api/calls").status_code == 401
    assert c.get("/health").json()["ok"] is True
    assert "Passwort" in c.get("/login").text


def test_login_sets_a_cookie_that_opens_the_app(gate_on):
    c = client()
    assert c.post("/login", data={"password": "falsch"}).status_code == 401
    ok = c.post("/login", data={"password": "geheim"})
    assert ok.status_code == 303 and ok.headers["location"] == "/"
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert c.get("/api/calls").status_code == 200                 # TestClient keeps the cookie
    c.get("/logout")
    assert c.get("/api/calls").status_code == 401


def test_login_is_blocked_after_too_many_wrong_passwords(gate_on):
    c = client()
    for _ in range(auth.MAX_FAILURES):
        c.post("/login", data={"password": "falsch"})
    assert c.post("/login", data={"password": "geheim"}).status_code == 429   # even the right one, for now


def test_without_password_the_app_is_open_as_before():
    c = client()
    assert c.get("/api/calls").status_code == 200
    assert c.get("/login").headers["location"] == "/"


def _ws_refusal(c, **kwargs):
    with c.websocket_connect("/ws", **kwargs) as ws:
        event = ws.receive_json()
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    return event, closed.value.code


def test_call_websocket_needs_the_cookie_and_our_origin(gate_on):
    c = client()
    event, code = _ws_refusal(c)
    assert event["type"] == "error" and "anmelden" in event["text"] and code == 1008
    c.post("/login", data={"password": "geheim"})
    event, code = _ws_refusal(c, headers={"origin": "https://evil.example"})
    assert code == 1008


# ---------- cost limits ----------
def test_concurrency_limit(monkeypatch):
    assert limits.too_many(5) is None                             # off by default
    monkeypatch.setenv("MAX_CONCURRENT_CALLS", "1")
    assert limits.too_many(0) is None
    assert limits.too_many(1) == limits.BUSY


def _call_with_cost(started, cost):
    return {"started_at": started, "ended_at": started, "end_reason": "completed", "settings": {},
            "transcript": [], "interview": {"topics": []}, "latencies": [], "usage": {"cost_usd": {"total": cost}}}


def test_budget_counts_the_last_24_hours(monkeypatch):
    now = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
    storage.save_call(_call_with_cost("2026-11-21T11:00:00+00:00", 5.00))   # 25 h ago: no longer counts
    storage.save_call(_call_with_cost("2026-11-22T09:00:00+01:00", 0.40))   # 08:00 UTC
    assert limits.over_budget(now) is None                        # off by default
    monkeypatch.setenv("DAILY_BUDGET_USD", "0.50")
    assert limits.over_budget(now) is None                        # 0.40 < 0.50
    storage.save_call(_call_with_cost("2026-11-22T11:30:00+00:00", 0.20))
    assert limits.over_budget(now) == limits.BUDGET               # 0.60 >= 0.50


def test_budget_fails_closed_when_the_database_is_down(monkeypatch):
    monkeypatch.setenv("DAILY_BUDGET_USD", "3")

    def down(since):
        raise storage.d1.D1Error("D1 not reachable")
    monkeypatch.setattr(storage, "cost_since", down)
    assert limits.over_budget() == limits.NO_DB


def test_busy_call_is_refused_politely(monkeypatch):
    import app.main as main
    monkeypatch.setenv("MAX_CONCURRENT_CALLS", "1")
    monkeypatch.setattr(main, "_active_calls", 1)                 # one call already running
    event, code = _ws_refusal(client())
    assert event == {"type": "error", "text": limits.BUSY}
