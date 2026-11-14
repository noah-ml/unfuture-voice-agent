"""Web server: serves the browser page and one WebSocket per call.

Start:  .venv\\Scripts\\python -m uvicorn app.main:app --port 8000
"""
import logging
from contextlib import asynccontextmanager

import aiohttp
from anthropic import AsyncAnthropic
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .config import APP_VERSION, ROOT, Settings
from .session import CallSession

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)-5s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("voice agent version %s", APP_VERSION)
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


@app.websocket("/ws")
async def call(ws: WebSocket):
    await CallSession(ws, ws.app.state.http, ws.app.state.claude, Settings()).run()
