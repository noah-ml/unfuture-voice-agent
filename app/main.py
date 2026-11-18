"""Web server: serves the browser page, the history of past calls (REST /api/calls), the settings
(REST /api/settings) and one WebSocket per call.

Start:  .venv\\Scripts\\python -m uvicorn app.main:app --port 8000
"""
import asyncio
import logging
from contextlib import asynccontextmanager

import aiohttp
from anthropic import AsyncAnthropic
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import storage, tracing, user_settings
from .config import APP_VERSION, ROOT
from .session import CallSession

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)-5s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("voice agent version %s", APP_VERSION)
    tracing.setup()   # Phoenix, only with PHOENIX_TRACING=1 (D44)
    imported = storage.import_json_calls()  # Phase 2 JSON calls / fallback files -> SQLite (once each)
    if imported:
        log.info("imported %d call(s) from JSON files into %s", imported, storage.DB_PATH.name)
    # One HTTP client and one Claude client for the whole server: connections get reused (faster).
    app.state.http = aiohttp.ClientSession()
    app.state.claude = AsyncAnthropic()
    yield
    await app.state.http.close()
    await app.state.claude.close()


app = FastAPI(title="Startup Voice Agent", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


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


@app.websocket("/ws")
async def call(ws: WebSocket):
    # every call starts with the settings saved at that moment; a running call keeps its settings
    settings = user_settings.for_call(await asyncio.to_thread(user_settings.load))
    await CallSession(ws, ws.app.state.http, ws.app.state.claude, settings).run()
