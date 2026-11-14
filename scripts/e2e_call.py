"""End-to-end test without a microphone: a simulated founder talks to the running server.

- Claude Haiku plays the founder of "Greenloop" from a fact sheet and answers each question of the agent.
  Its first answer on traction is deliberately vague -> the agent should follow up exactly once.
- Deepgram TTS (male voice "Julius") turns the founder's words into 16 kHz audio, like a microphone.
- The script connects to ws://127.0.0.1:8000/ws like the browser, streams that audio in real time
  (50 ms pieces, silence in between) and simulates playback of the agent's audio.
- At the end it prints the transcript, the latency per turn, the topic checklist and the stored result.

Run (server must be running):  .venv\\Scripts\\python scripts\\e2e_call.py
Tip: start the server with TTS_PROVIDER=deepgram to save ElevenLabs credits.
"""
import asyncio
import json
import os
import time
import wave
from pathlib import Path

import aiohttp
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "scripts" / "results"
load_dotenv(ROOT / ".env")

SERVER = "ws://127.0.0.1:8000/ws"
MIC_RATE, TTS_RATE = 16000, 24000
PIECE = 800  # samples = 50 ms
MAX_FOUNDER_TURNS = 14

FOUNDER = """Du spielst Lukas, Gründer von Greenloop aus Zürich, in einem Erstgespräch mit einer Investorin.
Fakten (nur diese verwenden):
- Produkt: Software + Kamera über der Abfalltonne in Kantinen; erkennt weggeworfene Speisen und schlägt vor,
  wo weniger eingekauft werden kann. Stand: MVP läuft in drei Piloten.
- Team: drei Gründer – Lukas (Informatiker, CEO), Sara (Gastronomin, 10 Jahre Kantinenleitung), Jonas (CTO,
  5 Jahre Bilderkennung bei einem Logistik-Startup). Dazu zwei Werkstudenten.
- Traktion: drei Piloten seit Mai (zwei Spitäler, eine Uni-Mensa), noch nicht bezahlt; in den Piloten 18 Prozent
  weniger Lebensmittelabfall; zwei Absichtserklärungen für bezahlte Verträge ab Januar, je 900 Franken pro Monat.
- Markt: rund 3000 Gemeinschaftsküchen in der Schweiz, 40000 in der DACH-Region; Wettbewerber Winnow und Leanpath,
  beide teuer und für Großküchen in Hotels gedacht; Greenloop ist günstiger und auf Kantinen zugeschnitten.
- Finanzierung: 800000 Franken, für zwei Entwickler, Vertrieb in der Deutschschweiz und 18 Monate Runway.
- Runde: Pre-Seed als Wandeldarlehen, Abschluss bis Ende März, ein Business Angel hat 100000 Franken zugesagt.
Regeln: Antworte nur auf die gestellte Frage, gesprochen und natürlich, ein bis drei Sätze.
Schreibe Zahlen als Wörter, so wie man sie spricht (z. B. „achthunderttausend Franken“), nie als Ziffern.
Die ERSTE Frage zur Traktion beantwortest du vage („Wir haben schon ein paar Kunden, das läuft ganz gut.“);
erst auf Nachfrage nennst du Zahlen. Weißt du etwas nicht, sag, dass du es gern nachreichst.
Fragt die Analystin, ob du noch etwas ergänzen möchtest, sag, dass das alles war.
Verabschiedet sie sich, verabschiede dich kurz."""


async def founder_line(claude: AsyncAnthropic, history: list[dict]) -> str:
    r = await claude.messages.create(model="claude-haiku-5-5", max_tokens=300, system=FOUNDER, messages=history,
                                     thinking={"type": "disabled"}, output_config={"effort": "low"})
    return next(b.text for b in r.content if b.type == "text").strip()


async def founder_audio(http: aiohttp.ClientSession, text: str) -> bytes:
    url = ("https://api.deepgram.com/v1/speak?model=aura-2-julius-de&encoding=linear16"
           f"&sample_rate={MIC_RATE}&container=none")
    async with http.post(url, headers={"Authorization": f"Token {os.environ['DEEPGRAM_API_KEY']}"},
                         json={"text": text}) as r:
        r.raise_for_status()
        return await r.read()


class FakeBrowser:
    def __init__(self, ws):
        self.ws = ws
        self.outgoing = bytearray()      # founder audio waiting to be "spoken"
        self.agent_audio = bytearray()
        self.play_until = 0.0            # simulated speaker: when the queued audio would end
        self.playing = False
        self.events: list[dict] = []
        self.agent_text: list[str] = []  # agent sentences since the founder last spoke
        self.idle = asyncio.Event()
        self.ended = asyncio.Event()

    async def mic(self):
        """Sends 50 ms of audio every 50 ms: founder speech if queued, otherwise silence."""
        next_t = time.perf_counter()
        silence = bytes(PIECE * 2)
        while not self.ended.is_set():
            if self.outgoing:
                piece, self.outgoing = bytes(self.outgoing[:PIECE * 2]), self.outgoing[PIECE * 2:]
                piece = piece.ljust(PIECE * 2, b"\0")
            else:
                piece = silence
            await self.ws.send_bytes(piece)
            if self.playing and time.perf_counter() >= self.play_until:
                self.playing = False
                await self.ws.send_str(json.dumps({"type": "playback_idle"}))
                self.idle.set()
            next_t += PIECE / MIC_RATE
            await asyncio.sleep(max(0.0, next_t - time.perf_counter()))

    async def receive(self):
        async for msg in self.ws:
            if msg.type == aiohttp.WSMsgType.BINARY:
                now = time.perf_counter()
                self.play_until = max(self.play_until, now) + len(msg.data) / 2 / TTS_RATE
                self.playing = True
                self.agent_audio += msg.data
            elif msg.type == aiohttp.WSMsgType.TEXT:
                ev = json.loads(msg.data)
                self.events.append(ev)
                if ev["type"] == "agent":
                    self.agent_text.append(ev["text"])
                if ev["type"] in ("user_final", "agent", "latency", "error", "interrupt", "state"):
                    print("  ", fmt(ev))
                if ev["type"] == "ended":
                    break
        self.ended.set()
        self.idle.set()


def fmt(ev: dict) -> str:
    if ev["type"] == "latency":
        return f"   [latency {ev['total']:.2f}s = pause {ev['endpointing']:.2f} + claude {ev['llm']:.2f} + voice {ev['tts']:.2f}]"
    if ev["type"] == "user_final":
        return f"FOUNDER: {ev['text']}"
    if ev["type"] == "agent":
        return f"AGENT:   {ev['text']}"
    if ev["type"] == "state":
        return "   [state] " + "  ".join(f"{t['title']}={t['status']}/{t['asked']}" for t in ev["topics"])
    return f"[{ev['type']}] {ev.get('text', '')}"


async def wait_until_agent_finished(browser: FakeBrowser, timeout=150.0):
    """Agent turn is over when its audio has 'played' and no new audio follows for a moment."""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline and not browser.ended.is_set():
        browser.idle.clear()
        await asyncio.wait_for(browser.idle.wait(), timeout=deadline - time.perf_counter())
        await asyncio.sleep(1.2)
        if not browser.playing:
            return
    if not browser.ended.is_set():
        raise TimeoutError("agent did not finish speaking")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    claude = AsyncAnthropic()
    history: list[dict] = []   # from the founder's point of view: agent = "user", founder = "assistant"
    async with aiohttp.ClientSession() as http, http.ws_connect(SERVER) as ws:
        browser = FakeBrowser(ws)
        await ws.send_str(json.dumps({"type": "start"}))
        tasks = [asyncio.create_task(browser.mic()), asyncio.create_task(browser.receive())]
        print("Call started")
        stopped_by_script = False
        for _ in range(MAX_FOUNDER_TURNS):
            await wait_until_agent_finished(browser)
            if browser.ended.is_set():
                break
            history.append({"role": "user", "content": " ".join(browser.agent_text)})
            browser.agent_text.clear()
            line = await founder_line(claude, history)
            history.append({"role": "assistant", "content": line})
            browser.outgoing += await founder_audio(http, line)
        else:
            stopped_by_script = True
            await ws.send_str(json.dumps({"type": "stop"}))
        await asyncio.wait_for(browser.ended.wait(), timeout=60)
        tasks[0].cancel()
    await claude.close()

    latencies = [e["total"] for e in browser.events if e["type"] == "latency"]
    results = [e for e in browser.events if e["type"] == "result"]
    errors = [e for e in browser.events if e["type"] == "error"]
    print(f"\nFounder turns: {len(latencies)} | errors: {len(errors)} | ended by: "
          f"{'script (stop button)' if stopped_by_script else 'agent (goodbye)'}")
    if latencies:
        print("Latency per turn: " + ", ".join(f"{x:.2f}s" for x in latencies)
              + f" | median {sorted(latencies)[len(latencies) // 2]:.2f}s")
    if results:
        print("\nFinal checklist:")
        for t in results[-1]["topics"]:
            print(f"   {t['title']:22s} {t['status']:6s} asked {t['asked']}x  {t['notes']}")
        print("\nStored result (save_result tool call):")
        print(json.dumps(results[-1]["result"], ensure_ascii=False, indent=2))
    with wave.open(str(OUT / "e2e_agent_audio.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TTS_RATE)
        w.writeframes(bytes(browser.agent_audio))


if __name__ == "__main__":
    asyncio.run(main())
