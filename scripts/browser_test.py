"""Real-browser test: Chrome with a fake microphone (a WAV file) talks to the running server.

Tests what the Python e2e test can't: the actual page (app.js, mic worklet, playback, checklist,
stop button, result card). Chrome is remote-controlled via the DevTools protocol; screenshots are saved.

Run (server must be running):  .venv\\Scripts\\python scripts\\browser_test.py [options]
  --history-only      no call, no API costs: only open the history of stored calls and take a screenshot
  --english           English founder (script + voice) and the setting language=en for this run
  --settings JSON     override settings for this run, e.g. --settings "{\\"address\\": \\"du\\"}"
Changed settings are restored afterwards.

Against a deployed copy (D54):  MILA_URL=https://mila-65fd.onrender.com  plus MILA_TEST_PASSWORD in .env
(never on the command line: it would land in the shell history). --settings works only locally.
"""
import argparse
import asyncio
import base64
import json
import os
import shutil
import subprocess
import time
import wave
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "scripts" / "results" / "browser"
load_dotenv(ROOT / ".env")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9333
BASE = os.environ.get("MILA_URL", "http://127.0.0.1:8000").rstrip("/")
RATE = 16000
# (silence before, founder line) - the third answer is deliberately vague
SCRIPT = [
    (9, "Hallo! Wir sind Greenloop aus Zürich. Wir bauen eine Software für Kantinen, die mit einer Kamera misst, "
        "welche Lebensmittel weggeworfen werden."),
    (14, "Wir sind zu dritt: ich als Informatiker, eine Gastronomin mit zehn Jahren Kantinenerfahrung und ein CTO "
         "aus der Bilderkennung."),
    (14, "Wir haben schon ein paar Kunden, das läuft ganz gut."),
]
SCRIPT_EN = [
    (9, "Hi! We are Greenloop from Zurich. We build software for canteens that uses a camera to measure "
        "which food gets thrown away."),
    (14, "There are three of us: me as a computer scientist, a chef with ten years of canteen experience, and a CTO "
         "with a background in image recognition."),
    (14, "We already have a few customers, it is going quite well."),
]
TAIL_SILENCE = 40


async def founder_wav(http, english: bool = False) -> Path:
    pcm = bytearray()
    voice = "aura-2-arcas-en" if english else "aura-2-julius-de"
    for silence, text in (SCRIPT_EN if english else SCRIPT):
        pcm += bytes(2 * int(RATE * silence))   # silence may be a fraction of a second
        url = (f"https://api.deepgram.com/v1/speak?model={voice}&encoding=linear16"
               f"&sample_rate={RATE}&container=none")
        async with http.post(url, headers={"Authorization": f"Token {os.environ['DEEPGRAM_API_KEY']}"},
                             json={"text": text}) as r:
            r.raise_for_status()
            pcm += await r.read()
    pcm += bytes(2 * RATE * TAIL_SILENCE)
    path = OUT / "founder_mic.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(pcm))
    return path


class Page:
    """Minimal DevTools-protocol client: send a command, wait for its answer."""

    def __init__(self, ws):
        self.ws = ws
        self.next_id = 0

    async def call(self, method: str, **params):
        self.next_id += 1
        my_id = self.next_id
        await self.ws.send_str(json.dumps({"id": my_id, "method": method, "params": params}))
        async for msg in self.ws:
            data = json.loads(msg.data)
            if data.get("id") == my_id:
                return data.get("result", {})

    async def js(self, expression: str):
        r = await self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")

    async def screenshot(self, name: str):
        r = await self.call("Page.captureScreenshot", format="png")
        (OUT / name).write_bytes(base64.b64decode(r["data"]))
        print(f"   screenshot: {OUT / name}")


STATE_JS = """(() => ({
  status: document.querySelector('#status-text').textContent,
  button: document.querySelector('#call-label').textContent,
  topics: [...document.querySelectorAll('.topic')].map(t => t.querySelector('.t').textContent + '=' + t.dataset.status),
  bubbles: document.querySelectorAll('.msg').length,
  result: !!document.querySelector('.result'),
  error: (document.querySelector('#error') || {}).textContent || '',   // React app (D48): only there when shown
  // the page itself must never scroll (only transcript / history / settings do): list what sticks out
  page: document.documentElement.scrollHeight > innerHeight + 1 ? 'PAGE SCROLLS: ' + [...document.querySelectorAll('body *')]
    .filter(e => e.getBoundingClientRect().bottom > innerHeight + 1 && e.getBoundingClientRect().height > 0)
    .slice(0, 4).map(e => (e.id || e.className) + '@' + Math.round(e.getBoundingClientRect().bottom)).join(', ') : '',
}))()"""


HISTORY_JS = """(() => ({
  items: document.querySelectorAll('.call-item').length,
  selected: (document.querySelector('.call-item[aria-current="true"] .ci-name') || {}).textContent,
  title: (document.querySelector('.detail-head h2') || {}).textContent,
  meta: (document.querySelector('.detail-meta') || {}).textContent,
  messages: document.querySelectorAll('.past-transcript .msg').length,
  result: !!document.querySelector('#call-detail .result'),
  message: (document.querySelector('.detail-message') || {}).textContent,
}))()"""


async def check_history(page: Page, screenshot: str):
    """Open the history view, wait until the newest call is shown, print what is visible, take a screenshot."""
    await page.js("document.querySelector('#history-btn').click()")
    for _ in range(20):
        await asyncio.sleep(0.5)
        h = await page.js(HISTORY_JS)
        if h.get("title") or h.get("message"):  # (undefined values do not come back from the page)
            break
    print(f"History: {h['items']} calls listed, open: {h.get('title')!r} ({h.get('meta')})")
    print(f"   transcript messages: {h['messages']}  result card: {h['result']}  {h.get('message', '')}")
    await page.screenshot(screenshot)
    return h


async def use_settings(http, overrides: dict) -> dict | None:
    """Saves the overrides on the server for this run; returns the previous settings (to restore) or None."""
    if not overrides:
        return None
    async with http.get(f"{BASE}/api/settings") as r:
        before = (await r.json())["settings"]
    async with http.put(f"{BASE}/api/settings", json={**before, **overrides}) as r:
        r.raise_for_status()
        print("Settings for this run:", json.dumps((await r.json())["settings"], ensure_ascii=False)[:300])
    return before


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history-only", action="store_true")
    ap.add_argument("--english", action="store_true")
    ap.add_argument("--settings", default="{}")
    args = ap.parse_args()
    history_only = args.history_only
    overrides = {**json.loads(args.settings), **({"language": "en"} if args.english else {})}
    OUT.mkdir(parents=True, exist_ok=True)
    profile = OUT / "chrome-profile"
    shutil.rmtree(profile, ignore_errors=True)
    async with aiohttp.ClientSession() as http:
        restore = None if history_only else await use_settings(http, overrides)
        mic = [] if history_only else [
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={await founder_wav(http, args.english)}%noloop"]
        chrome = subprocess.Popen([
            CHROME, "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={profile}", *mic,
            "--autoplay-policy=no-user-gesture-required", "--window-size=1280,900",
            *os.environ.get("CHROME_FLAGS", "").split(),   # e.g. CHROME_FLAGS=--force-prefers-reduced-motion (no wave)
            f"{BASE}/"])
        try:
            for _ in range(40):
                try:
                    async with http.get(f"http://127.0.0.1:{PORT}/json/list") as r:
                        targets = [t for t in await r.json() if t["type"] == "page" and t["url"].startswith(BASE)]
                    if targets:
                        break
                except aiohttp.ClientError:
                    pass
                await asyncio.sleep(0.5)
            async with http.ws_connect(targets[0]["webSocketDebuggerUrl"], max_msg_size=0) as ws:
                page = Page(ws)
                while await page.js("document.readyState") != "complete":
                    await asyncio.sleep(0.3)
                for i in range(240):   # a sleeping free service first shows its host's "waking up" page (~1 min)
                    if await page.js("location.pathname === '/login' || !!document.body.dataset.version"):
                        break
                    if i % 20 == 0:
                        print("   waiting for the app page:", await page.js("document.title"))
                    await asyncio.sleep(0.5)
                if await page.js("location.pathname") == "/login":       # password gate of a deployed copy
                    password = os.environ.get("MILA_TEST_PASSWORD")
                    if not password:
                        raise SystemExit("Login page shown - put MILA_TEST_PASSWORD=... into .env")
                    await page.js(f"document.querySelector('input[name=password]').value = {json.dumps(password)};"
                                  "document.querySelector('form').submit()")
                    for _ in range(60):
                        await asyncio.sleep(0.5)
                        if await page.js("location.pathname + document.readyState") == "/complete":
                            break
                    else:
                        raise SystemExit("Login failed - check MILA_TEST_PASSWORD")
                    print("Logged in at", BASE)
                print("Page version:", await page.js("document.body.dataset.version"))
                if history_only:
                    await check_history(page, "3_history.png")
                    return
                await page.js("document.querySelector('#call').click()")
                print("Call started - fake microphone plays the founder")
                t0 = time.perf_counter()
                while time.perf_counter() - t0 < 62:
                    await asyncio.sleep(6)
                    s = await page.js(STATE_JS)
                    print(f"   {time.perf_counter() - t0:4.0f}s  {s['status']:<20} bubbles={s['bubbles']}  "
                          f"{' '.join(s['topics'])}  {s['error']}  {s['page']}")
                await page.screenshot("1_during_call.png")
                print("Pressing stop ...")
                await page.js("document.querySelector('#call').click()")
                t1 = time.perf_counter()
                while time.perf_counter() - t1 < 40:
                    await asyncio.sleep(1)
                    s = await page.js(STATE_JS)
                    if s["result"] and s["button"].startswith("Neues"):
                        break
                print(f"   after {time.perf_counter() - t1:.0f}s: status={s['status']} button='{s['button']}' "
                      f"result card={s['result']} {s['error']}")
                await page.js("document.querySelector('.result') && document.querySelector('.result').scrollIntoView()")
                await page.screenshot("2_after_stop.png")
                await check_history(page, "3_history.png")  # the call just made must be the newest entry
        finally:
            chrome.terminate()
            if restore is not None:
                async with http.put(f"{BASE}/api/settings", json=restore) as r:
                    print("Settings restored:", r.status)


if __name__ == "__main__":
    asyncio.run(main())
