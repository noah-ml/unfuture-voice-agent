"""Cloudflare D1 over its REST API: the call history when the app runs in the cloud (D52).

Why not the SQLite file? A Cloudflare container gets a fresh, empty disk every time it wakes up, so a file
would lose every call. D1 is SQLite run by Cloudflare: same SQL, but the data lives outside the container.

How it works: every query is one HTTPS request
    POST https://api.cloudflare.com/client/v4/accounts/<account>/d1/database/<database>/query
    Authorization: Bearer <API token with "D1 Edit" permission>
    body {"sql": "...", "params": [...]}                    one statement
    body {"batch": [{"sql": ..., "params": [...]}, ...]}    several statements, run together in order
The answer has one entry per statement: {"results": [rows as dicts], "meta": {"changes", "last_row_id", ...}}.

Blocking on purpose (urllib, no asyncio): storage.py is called from worker threads (asyncio.to_thread and
plain "def" endpoints), exactly like the SQLite version. No extra dependency.
"""
import json
import logging
import os
import random
import time
import urllib.error
import urllib.request

log = logging.getLogger("d1")

API = "https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query"
TIMEOUT_S = 10
READ_ATTEMPTS = 3          # reads are retried; writes are not (see _post)


class D1Error(Exception):
    """D1 refused the query or could not be reached."""


def configured() -> bool:
    return all(os.environ.get(k) for k in ("D1_ACCOUNT_ID", "D1_DATABASE_ID", "D1_API_TOKEN"))


def run(statements: list[tuple[str, tuple]]) -> list[dict]:
    """Run statements in order. Returns one {"rows", "changes", "last_row_id"} per statement."""
    if len(statements) == 1:
        sql, params = statements[0]
        body = {"sql": sql, "params": list(params)}
    else:
        body = {"batch": [{"sql": sql, "params": list(params)} for sql, params in statements]}
    reading = all(sql.lstrip().upper().startswith(("SELECT", "PRAGMA")) for sql, _ in statements)
    answer = _post(body, attempts=READ_ATTEMPTS if reading else 1)
    out = []
    for part in answer.get("result") or []:
        meta = part.get("meta") or {}
        out.append({"rows": part.get("results") or [], "changes": meta.get("changes", 0),
                    "last_row_id": meta.get("last_row_id")})
    if len(out) != len(statements):
        raise D1Error(f"expected {len(statements)} results, got {len(out)}")
    return out


def _post(body: dict, attempts: int) -> dict:
    """One HTTPS request to D1, retried with growing pauses for reads.

    Writes get ONE attempt: if the answer is lost after D1 already stored the call, a retry would store it
    twice (the request is not idempotent). A failed write goes to the JSON fallback instead (storage.py)."""
    url = API.format(account=os.environ["D1_ACCOUNT_ID"], database=os.environ["D1_DATABASE_ID"])
    data = json.dumps(body, ensure_ascii=False).encode()
    headers = {"Authorization": f"Bearer {os.environ['D1_API_TOKEN']}", "Content-Type": "application/json"}
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, headers, method="POST"),
                                        timeout=TIMEOUT_S) as resp:
                answer = json.loads(resp.read())
            if not answer.get("success", False):
                raise D1Error(_errors(answer))
            return answer
        except urllib.error.HTTPError as err:
            detail = _errors(_json_or_empty(err.read()))
            retry = err.code == 429 or err.code >= 500        # busy / Cloudflare-side problem: worth another try
            if not retry or attempt == attempts:
                raise D1Error(f"HTTP {err.code}: {detail}") from err
        except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
            if attempt == attempts:
                raise D1Error(f"D1 not reachable: {err}") from err
        pause = 0.3 * 3 ** (attempt - 1) * random.uniform(0.8, 1.2)   # 0.3 s, 0.9 s ... with jitter
        log.warning("D1 attempt %d/%d failed - retrying in %.1f s", attempt, attempts, pause)
        time.sleep(pause)
    raise D1Error("unreachable")  # loop always returns or raises


def _json_or_empty(raw: bytes) -> dict:
    try:
        return json.loads(raw)
    except ValueError:
        return {}


def _errors(answer: dict) -> str:
    errors = answer.get("errors") or []
    return "; ".join(str(e.get("message", e)) for e in errors) or "unknown error"
