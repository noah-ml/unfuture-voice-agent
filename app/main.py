"""Web server: serves the browser page, the history of past calls (REST /api/calls), the settings
(REST /api/settings) and one WebSocket per call. In the cloud also: password gate (/login), cost limits,
health check (/health) for Cloudflare (D52, D53).

Start:  .venv\\Scripts\\python -m uvicorn app.main:app --port 8000
"""
import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from urllib.parse import parse_qs

import aiohttp
from anthropic import AsyncAnthropic
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import auth, limits, storage, tracing, user_settings
from .config import APP_VERSION, ROOT
from .session import CallSession

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)-5s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("voice agent version %s", APP_VERSION)
    tracing.setup()   # Phoenix, only with PHOENIX_TRACING=1 (D44)
    auth.check_config()
    log.info("storage: %s", storage.backend())
    try:
        await asyncio.to_thread(storage.load_settings)   # D1: creates the tables now, not during the first call
        imported = await asyncio.to_thread(storage.import_json_calls)  # JSON calls / fallback files -> database
        if imported:
            log.info("imported %d call(s) from JSON files", imported)
    except storage.DB_ERRORS:
        log.exception("database not reachable at start - history will fail until it is")
    # One HTTP client and one Claude client for the whole server: connections get reused (faster).
    app.state.http = aiohttp.ClientSession()
    app.state.claude = AsyncAnthropic()
    yield
    await app.state.http.close()
    await app.state.claude.close()


app = FastAPI(title="Startup Voice Agent", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.middleware("http")
async def password_gate(request: Request, call_next):
    """Every request without a valid session cookie is turned away (only if APP_PASSWORD is set, D53)."""
    path = request.url.path
    if auth.enabled() and path not in auth.PUBLIC_PATHS and not auth.valid(request.cookies.get(auth.COOKIE)):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Nicht angemeldet"}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    return await call_next(request)


@app.middleware("http")
async def no_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"  # always load the newest page/JS during development
    return response


@app.get("/")
async def index():
    # The page carries the code version; app.js compares it with the server's and reloads if outdated.
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("__VERSION__", APP_VERSION))


# ---------- health check + login (D53) ----------
@app.get("/health")
async def health():
    # Cloudflare asks this until it answers: only then does it send real requests to the container.
    return {"ok": True, "version": APP_VERSION}


@app.get("/login")
async def login_form():
    if not auth.enabled():
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(auth.login_page())


@app.post("/login")
async def login(request: Request):
    ip = auth.client_ip(request.headers, request.client.host if request.client else "?")
    if auth.blocked(ip):
        return HTMLResponse(auth.login_page("Zu viele Versuche. Bitte in 15 Minuten noch einmal."), status_code=429)
    # the form arrives as "password=..." (URL-encoded); parsed by hand, so no extra package is needed
    password = parse_qs((await request.body()).decode(), keep_blank_values=True).get("password", [""])[0]
    if not auth.check_password(password):
        auth.record_failure(ip)
        log.warning("login failed from %s", ip)
        return HTMLResponse(auth.login_page("Falsches Passwort."), status_code=401)
    log.info("login from %s", ip)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(auth.COOKIE, auth.new_token(), max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=request.url.scheme == "https", path="/")
    return response


@app.get("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(auth.COOKIE, path="/")
    return response


# ---------- history of past calls (REST) ----------
# Plain "def" (not "async def"): FastAPI runs these in a worker thread, so the blocking SQLite
# calls never pause a call that is running at the same time.
@app.get("/api/calls")
def calls_list():
    return storage.list_calls()


@app.get("/api/calls/{call_id}")
def calls_get(call_id: int):
    call = storage.get_call(call_id)
    if call is None:
        raise HTTPException(404, "Gespräch nicht gefunden")
    return call


@app.delete("/api/calls/{call_id}")
def calls_delete(call_id: int):
    if not storage.delete_call(call_id):
        raise HTTPException(404, "Gespräch nicht gefunden")
    return {"deleted": call_id}


# ---------- settings (REST) ----------
@app.get("/api/settings")
def settings_get():
    return {"settings": user_settings.load().model_dump(), "defaults": user_settings.UserSettings().model_dump()}


@app.put("/api/settings")
def settings_put(new: user_settings.UserSettings):
    # FastAPI has already checked the body against UserSettings - invalid values never get here (HTTP 422)
    user_settings.save(new)
    log.info("settings saved: %s, %s, %s, voice %s, patience %s, %d topics", new.agent_name, new.language,
             new.address, new.voice, new.patience, sum(t.enabled for t in new.topics))
    return {"settings": new.model_dump()}


_active_calls = 0   # calls running right now (one server process; for MAX_CONCURRENT_CALLS)


async def _refuse(ws: WebSocket, text: str, code: int = 1000):
    """Say no politely: the page shows the text like any other error."""
    await ws.accept()
    await ws.send_json({"type": "error", "text": text})
    await ws.close(code)


@app.websocket("/ws")
async def call(ws: WebSocket):
    global _active_calls
    # The HTTP middleware does not see WebSockets, so the gate is checked here once more.
    if auth.enabled() and not (auth.valid(ws.cookies.get(auth.COOKIE)) and auth.same_origin(ws.headers)):
        log.warning("call refused: not logged in or foreign origin %s", ws.headers.get("origin"))
        return await _refuse(ws, "Nicht angemeldet. Bitte die Seite neu laden und anmelden.", code=1008)
    if busy := limits.too_many(_active_calls):
        return await _refuse(ws, busy)
    _active_calls += 1   # counted before the next "await", so two calls arriving together cannot both slip in
    try:
        if over := await asyncio.to_thread(limits.over_budget):
            return await _refuse(ws, over)
        # every call starts with the settings saved at that moment; a running call keeps its settings
        settings = user_settings.for_call(await asyncio.to_thread(user_settings.load))
        session = CallSession(ws, ws.app.state.http, ws.app.state.claude, settings)
        await asyncio.wait_for(session.run(), timeout=limits.max_call_seconds())
    except TimeoutError:   # safety net: the call is stored as "disconnected" by the session itself
        log.warning("call reached MAX_CALL_MINUTES - closed")
        with contextlib.suppress(Exception):
            await ws.close()
    finally:
        _active_calls -= 1
