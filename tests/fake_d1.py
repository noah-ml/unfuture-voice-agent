"""A stand-in for Cloudflare's D1 REST API, so storage tests run without an account or internet.

It replaces urllib.request.urlopen inside app/d1.py: every request body is executed on a local SQLite file
(D1 *is* SQLite) and the answer is shaped like the real API's JSON. `fail_next` makes the next requests fail
with an HTTP status, to test retries.
"""
import io
import json
import sqlite3
import urllib.error


class FakeD1:
    def __init__(self, path):
        self.path = path
        self.requests = 0
        self.fail_next: list[int] = []      # e.g. [500, 500] -> the next two requests answer HTTP 500

    def urlopen(self, request, timeout=None):
        self.requests += 1
        assert request.get_header("Authorization").startswith("Bearer ")
        if self.fail_next:
            code = self.fail_next.pop(0)
            body = io.BytesIO(json.dumps({"success": False, "errors": [{"message": "fake outage"}]}).encode())
            raise urllib.error.HTTPError(request.full_url, code, "fake", {}, body)
        body = json.loads(request.data)
        statements = body["batch"] if "batch" in body else [body]
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        try:
            with con:                                        # one transaction for the whole request, like D1
                results = []
                for st in statements:
                    cur = con.execute(st["sql"], st.get("params", []))
                    rows = [dict(r) for r in cur.fetchall()] if cur.description else []
                    results.append({"success": True, "results": rows,
                                    "meta": {"changes": max(cur.rowcount, 0), "last_row_id": cur.lastrowid}})
        except sqlite3.Error as err:
            body = io.BytesIO(json.dumps({"success": False, "errors": [{"message": str(err)}]}).encode())
            raise urllib.error.HTTPError(request.full_url, 400, "bad request", {}, body)
        finally:
            con.close()
        return _Response({"success": True, "errors": [], "messages": [], "result": results})


class _Response:
    def __init__(self, answer):
        self._data = json.dumps(answer).encode()

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def use_fake_d1(monkeypatch, tmp_path):
    """Switch storage to D1 and route its HTTPS requests to a FakeD1. Returns the fake."""
    from app import d1, storage
    fake = FakeD1(tmp_path / "fake_d1.db")
    monkeypatch.setenv("STORAGE_BACKEND", "d1")
    monkeypatch.setenv("D1_ACCOUNT_ID", "acc")
    monkeypatch.setenv("D1_DATABASE_ID", "db")
    monkeypatch.setenv("D1_API_TOKEN", "token")
    monkeypatch.setattr(d1.urllib.request, "urlopen", fake.urlopen)
    monkeypatch.setattr(d1.time, "sleep", lambda s: None)    # no real waiting between retries
    monkeypatch.setattr(storage, "_d1_ready", False)
    return fake
