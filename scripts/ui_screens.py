"""Screenshots of the page without a call (no API costs): start screen, settings, phone width.
Also reports whether anything makes the page scroll (it should never: only the transcript scrolls).

Run (server must be running):  .venv\\Scripts\\python scripts\\ui_screens.py
Screenshots land in scripts/results/browser/ (ui_start.png, ui_settings.png, ui_phone.png, ui_phone_settings.png).
"""
import asyncio
import subprocess
import sys
from pathlib import Path

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_test import CHROME, OUT, PORT, Page  # noqa: E402

OVERFLOW_JS = """(() => {
  const vh = innerHeight, vw = innerWidth, de = document.documentElement;
  const tall = [...document.querySelectorAll('body *')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.height > 0 && (r.bottom > vh + 1 || r.right > vw + 1) && getComputedStyle(e).position !== 'fixed';
  }).slice(0, 6).map(e => (e.id ? '#' + e.id : e.tagName.toLowerCase() + '.' + [...e.classList].join('.')) +
                       ' bottom=' + Math.round(e.getBoundingClientRect().bottom) + ' right=' + Math.round(e.getBoundingClientRect().right));
  return {viewport: vw + 'x' + vh, scrollHeight: de.scrollHeight, scrollWidth: de.scrollWidth, overflowing: tall};
})()"""


# the live call view filled with sample content: server-style events through the app's own handler (D48, no server call)
FAKE_CALL_JS = """(() => {
  const send = (ev) => window.__mila.inject(ev);
  send({type: '_open'});
  const lines = [
    ['user', 'Wir sind Greenloop aus Zürich. Wir bauen eine Kamera-Software für Kantinen.'],
    ['agent', 'Kamera-Software für Kantinen. Wie weit ist das Produkt inzwischen?'],
    ['user', 'Das MVP läuft seit Mai in drei Pilotkantinen.'],
    ['agent', 'Drei Pilotkantinen seit Mai. Wer steckt hinter Greenloop, wie ist Ihr Team aufgestellt?'],
    ['user', 'Wir sind zu dritt: ich als Informatiker, eine Gastronomin mit zehn Jahren Kantinenerfahrung und ein CTO aus der Bilderkennung.'],
    ['agent', 'Zehn Jahre Kantinenerfahrung, okay. Gibt es schon zahlende Kunden?'],
    ['user', 'Wir haben schon ein paar Kunden, das läuft ganz gut.'],
    ['agent', 'Verstehe. Wie viele sind es genau, und seit wann arbeiten Sie mit ihnen?'],
  ];
  lines.forEach(([role, text], turn) => send(role === 'user' ? {type: 'user_final', text} : {type: 'agent', text, turn}));
  const titles = ['Team', 'Produkt & Stand', 'Traktion', 'Markt & Wettbewerb', 'Finanzierungsbedarf', 'Geplante Runde'];
  send({type: 'state', topics: titles.map((title, i) => ({title, status: i < 2 ? 'clear' : i === 2 ? 'vague' : 'open', notes: '', asked: 1, closed: false}))});
  send({type: 'status', state: 'speaking'});
  return true;
})()"""


async def shot(page: Page, name: str):
    await asyncio.sleep(0.6)
    print(name, await page.js(OVERFLOW_JS))
    await page.screenshot(name)


async def main():
    profile = OUT / "chrome-profile-ui"
    chrome = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={profile}",
                               "--window-size=1280,845", "http://127.0.0.1:8000/"])
    try:
        async with aiohttp.ClientSession() as http:
            targets = []
            for _ in range(40):
                try:
                    async with http.get(f"http://127.0.0.1:{PORT}/json/list") as r:
                        targets = [t for t in await r.json() if t["type"] == "page" and "8000" in t["url"]]
                    if targets:
                        break
                except aiohttp.ClientError:
                    pass
                await asyncio.sleep(0.5)
            async with http.ws_connect(targets[0]["webSocketDebuggerUrl"], max_msg_size=0) as ws:
                page = Page(ws)
                # light design is the main look (D48); SCHEME=dark shows the dark variant
                await page.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme",
                                "value": __import__("os").environ.get("SCHEME", "light")}])
                scale = float(__import__("os").environ.get("SCALE", "1"))   # SCALE=2: retina shots for the README
                if scale != 1:
                    await page.call("Emulation.setDeviceMetricsOverride", width=1280, height=800,
                                    deviceScaleFactor=scale, mobile=False)
                while await page.js("document.readyState") != "complete":
                    await asyncio.sleep(0.3)
                await shot(page, "ui_start.png")
                await page.js("document.querySelector('#history-btn').click()")   # history: response-time chart
                for _ in range(20):
                    if await page.js("!!document.querySelector('.lat-card')"):
                        break
                    await asyncio.sleep(0.3)
                await page.js("document.querySelector('.lat-card')?.scrollIntoView({block: 'center'})")
                await shot(page, "ui_history_latency.png")
                await page.js("document.querySelector('#history-btn').click()")
                await page.js("document.querySelector('#settings-btn').click()")
                await shot(page, "ui_settings.png")
                await page.js("document.querySelector('#settings-cancel').click()")
                await page.js(FAKE_CALL_JS)
                await shot(page, "ui_call.png")
                await page.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=scale, mobile=True)
                await shot(page, "ui_phone_call.png")
                await page.js("location.reload()")
                await asyncio.sleep(1.5)
                await shot(page, "ui_phone.png")
                await page.js("document.querySelector('#settings-btn').click()")
                await shot(page, "ui_phone_settings.png")
    finally:
        chrome.terminate()


if __name__ == "__main__":
    asyncio.run(main())
