"""Password gate for the deployed app (D53). Switched OFF when APP_PASSWORD is not set (PC, Mac, tests).

Flow:
  1. Any page without a valid session cookie -> redirect to /login (API calls get 401 instead).
  2. /login checks the password and sets the cookie "mila_session" = "<expiry>.<signature>".
  3. Every later request (and the call WebSocket) sends the cookie back; we only check the signature.

The signature is an HMAC: a hash of the expiry time mixed with a server secret (SESSION_SECRET). Without the
secret nobody can make a valid cookie, and changing the expiry breaks the signature. Nothing is stored on the
server, so it survives restarts of the container - as long as SESSION_SECRET stays the same.
The password's hash is mixed in too: changing APP_PASSWORD logs everybody out.
"""
import hashlib
import hmac
import logging
import os
import secrets
import time
from urllib.parse import urlsplit

log = logging.getLogger("auth")

COOKIE = "mila_session"
SESSION_DAYS = 7
PUBLIC_PATHS = {"/login", "/health"}        # reachable without logging in
MAX_FAILURES = 5                            # wrong passwords per IP address ...
FAILURE_WINDOW_S = 15 * 60                  # ... within 15 minutes -> blocked for the rest of the window

_random_secret = secrets.token_hex(32)      # only used if SESSION_SECRET is missing (cookies die on restart)
_failures: dict[str, list[float]] = {}


def enabled() -> bool:
    return bool(os.environ.get("APP_PASSWORD"))


def _secret() -> bytes:
    return (os.environ.get("SESSION_SECRET") or _random_secret).encode()


def check_config():
    """Called once at server start: say clearly if the gate is off or weak."""
    if not enabled():
        log.info("password gate OFF (APP_PASSWORD not set) - fine locally, never in the cloud")
    elif not os.environ.get("SESSION_SECRET"):
        log.warning("SESSION_SECRET not set - using a random one; everybody is logged out on every restart")


def _sign(expires: int) -> str:
    password = hashlib.sha256(os.environ.get("APP_PASSWORD", "").encode()).hexdigest()
    return hmac.new(_secret(), f"{expires}|{password}".encode(), hashlib.sha256).hexdigest()


def new_token(now: float | None = None) -> str:
    expires = int((now if now is not None else time.time()) + SESSION_DAYS * 86400)
    return f"{expires}.{_sign(expires)}"


def valid(token: str | None, now: float | None = None) -> bool:
    """Is this cookie value a session we issued that has not expired? Always True when the gate is off."""
    if not enabled():
        return True
    expires, _, signature = (token or "").partition(".")
    if not expires.isdigit() or int(expires) < (now if now is not None else time.time()):
        return False
    return hmac.compare_digest(signature, _sign(int(expires)))   # constant time: no hints from timing


def check_password(given: str) -> bool:
    want = os.environ.get("APP_PASSWORD", "")
    # compare hashes (same length) in constant time, so the answer time says nothing about the password
    return bool(want) and hmac.compare_digest(hashlib.sha256(given.encode()).digest(),
                                              hashlib.sha256(want.encode()).digest())


# ---------- brute-force protection ----------
def client_ip(headers, fallback: str) -> str:
    """Cloudflare puts the visitor's real address in CF-Connecting-IP; locally it is the socket address."""
    return headers.get("cf-connecting-ip") or fallback


def blocked(ip: str, now: float | None = None) -> bool:
    now = now if now is not None else time.time()
    recent = [t for t in _failures.get(ip, []) if now - t < FAILURE_WINDOW_S]
    _failures[ip] = recent
    return len(recent) >= MAX_FAILURES


def record_failure(ip: str, now: float | None = None):
    _failures.setdefault(ip, []).append(now if now is not None else time.time())


# ---------- WebSocket origin check ----------
def same_origin(headers) -> bool:
    """A WebSocket may only be opened by our own page (Origin = our address). Stops another website from
    opening a call with the visitor's cookie ("cross-site WebSocket hijacking"). Clients that are not
    browsers send no Origin; they still need the cookie."""
    origin = headers.get("origin")
    if not origin:
        return True
    host = headers.get("x-forwarded-host") or headers.get("host")   # the Worker passes the public host on
    return urlsplit(origin).netloc == host


# ---------- the page ----------
def login_page(error: str = "") -> str:
    message = f'<p class="err" role="alert">{error}</p>' if error else ""   # error texts are our own constants
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mila – Anmeldung</title>
<style>
  :root {{ --bg:#f7f6f2; --card:#fff; --ink:#1d1d1b; --soft:#6b6a65; --line:#e4e2db; --accent:#2f6b5a; --err:#b4432f; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg:#121413; --card:#1b1e1d; --ink:#ecebe6; --soft:#9a9a94; --line:#2c302e; --accent:#6fb59e; --err:#ec8a74; }}
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; min-height:100vh; display:grid; place-items:center; padding:16px; background:var(--bg);
         color:var(--ink); font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; }}
  form {{ width:100%; max-width:340px; background:var(--card); border:1px solid var(--line); border-radius:16px;
         padding:28px; display:grid; gap:14px; }}
  h1 {{ margin:0; font-size:22px; font-weight:600; }}
  p {{ margin:0; color:var(--soft); font-size:14px; }}
  input {{ font:inherit; padding:10px 12px; border-radius:10px; border:1px solid var(--line); background:var(--bg); color:var(--ink); }}
  input:focus {{ outline:2px solid var(--accent); outline-offset:1px; }}
  button {{ font:inherit; font-weight:600; padding:10px 12px; border:0; border-radius:10px; background:var(--accent);
           color:#fff; cursor:pointer; }}
  .err {{ color:var(--err); }}
</style></head>
<body><form method="post" action="/login">
  <h1>Mila</h1><p>Erstgespräch-Agentin. Bitte das Passwort eingeben.</p>
  <input type="password" name="password" autocomplete="current-password" aria-label="Passwort" required autofocus>
  {message}<button type="submit">Anmelden</button>
</form></body></html>"""
