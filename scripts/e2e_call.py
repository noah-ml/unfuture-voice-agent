"""End-to-end test without a microphone: a simulated founder talks to the running server.

- Claude Haiku plays a founder persona (default "Lukas" of Greenloop) from a fact sheet and answers each question
  of the agent. Lukas' first answer on traction is deliberately vague -> the agent should follow up exactly once.
- Deepgram TTS (the persona's voice) turns the founder's words into 16 kHz audio, like a microphone.
- The script connects to ws://127.0.0.1:8000/ws like the browser, streams that audio in real time
  (50 ms pieces, silence in between) and simulates playback of the agent's audio.
- At the end it prints the transcript, the latency per turn, the topic checklist and the stored result.

Run (server must be running):  .venv\\Scripts\\python scripts\\e2e_call.py [--persona lukas|tobias|petra|david|alex]
Personas (founder styles, facts): scripts/personas.py. eval_calls.py runs several calls as a Phoenix experiment.
Tip: start the server with TTS_PROVIDER=deepgram to save ElevenLabs credits.
"""
import argparse
import asyncio
import json
import os
import sys
import time
import wave
from pathlib import Path

import aiohttp
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "scripts" / "results"
load_dotenv(ROOT / ".env")

SERVER = "ws://127.0.0.1:8000/ws"
MIC_RATE, TTS_RATE = 16000, 24000
PIECE = 800  # samples = 50 ms
MAX_FOUNDER_TURNS = 14

from personas import PERSONAS, founder_prompt  # noqa: E402

HTTP_API = "http://127.0.0.1:8000/api/settings"
settings_lock = asyncio.Lock()   # settings are global on the server: one call connects at a time


async def founder_line(claude: AsyncAnthropic, history: list[dict], system: str) -> str:
    r = await claude.messages.create(model="claude-haiku-5-5", max_tokens=300, system=system, messages=history,
                                     thinking={"type": "disabled"}, output_config={"effort": "low"})
    return next(b.text for b in r.content if b.type == "text").strip()


async def founder_audio(http: aiohttp.ClientSession, text: str, voice: str = "aura-2-julius-de") -> bytes:
    url = (f"https://api.deepgram.com/v1/speak?model={voice}&encoding=linear16"
           f"&sample_rate={MIC_RATE}&container=none")
    async with http.post(url, headers={"Authorization": f"Token {os.environ['DEEPGRAM_API_KEY']}"},
                         json={"text": text}) as r:
        r.raise_for_status()
        return await r.read()


class FakeBrowser:
    def __init__(self, ws, verbose: bool = True):
        self.ws = ws
        self.verbose = verbose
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
                if self.verbose and ev["type"] in ("user_final", "agent", "latency", "error", "interrupt", "state"):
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


async def connect(http: aiohttp.ClientSession, overrides: dict):
    """Opens the call with the persona's settings (e.g. English) and restores the server settings at once:
    a call reads the settings when it connects, so parallel calls don't see each other's settings."""
    async with settings_lock:
        before = None
        if overrides:
            async with http.get(HTTP_API) as r:
                before = (await r.json())["settings"]
            async with http.put(HTTP_API, json={**before, **overrides}) as r:
                r.raise_for_status()
        try:
            ws = await http.ws_connect(SERVER)
            await ws.send_str(json.dumps({"type": "start"}))
        finally:
            if before is not None:
                async with http.put(HTTP_API, json=before) as r:
                    r.raise_for_status()
    return ws


async def run_call(persona: str = "lukas", verbose: bool = True) -> dict:
    """One full simulated call with this founder persona. Returns what the browser saw (events) + a summary."""
    p = PERSONAS[persona]
    system = founder_prompt(persona)
    claude = AsyncAnthropic()
    history: list[dict] = []   # from the founder's point of view: agent = "user", founder = "assistant"
    started = time.perf_counter()
    async with aiohttp.ClientSession() as http:
        ws = await connect(http, p["settings"])
        browser = FakeBrowser(ws, verbose)
        tasks = [asyncio.create_task(browser.mic()), asyncio.create_task(browser.receive())]
        if verbose:
            print(f"Call started (persona {persona})")
        stopped_by_script = False
        try:
            for _ in range(MAX_FOUNDER_TURNS):
                await wait_until_agent_finished(browser)
                if browser.ended.is_set():
                    break
                history.append({"role": "user", "content": " ".join(browser.agent_text)})
                browser.agent_text.clear()
                line = await founder_line(claude, history, system)
                history.append({"role": "assistant", "content": line})
                browser.outgoing += await founder_audio(http, line, p["voice"])
            else:
                stopped_by_script = True
                await ws.send_str(json.dumps({"type": "stop"}))
            await asyncio.wait_for(browser.ended.wait(), timeout=60)
        finally:
            tasks[0].cancel()
            await ws.close()
    await claude.close()
    results = [e for e in browser.events if e["type"] == "result"]
    return {
        "persona": persona,
        "seconds": round(time.perf_counter() - started),
        "ended_by": "script (stop button)" if stopped_by_script else "agent (goodbye)",
        "transcript": [{"who": "founder" if e["type"] == "user_final" else "mila", "text": e["text"]}
                       for e in browser.events if e["type"] in ("user_final", "agent")],
        "latencies": [{k: e[k] for k in ("total", "endpointing", "llm", "tts")} for e in browser.events
                      if e["type"] == "latency"],
        "errors": [e.get("text", "") for e in browser.events if e["type"] == "error"],
        "topics": results[-1]["topics"] if results else [],
        "result": results[-1]["result"] if results else None,
        "cost": results[-1].get("cost") if results else None,
        "call_id": results[-1].get("call_id") if results else None,
        "_events": browser.events, "_audio": bytes(browser.agent_audio),
    }


def print_report(call: dict):
    latencies = [x["total"] for x in call["latencies"]]
    print(f"\nFounder turns: {len(latencies)} | errors: {len(call['errors'])} | ended by: {call['ended_by']}")
    if latencies:
        print("Latency per turn: " + ", ".join(f"{x:.2f}s" for x in latencies)
              + f" | median {sorted(latencies)[len(latencies) // 2]:.2f}s")
    if call["topics"]:
        print("\nFinal checklist:")
        for t in call["topics"]:
            print(f"   {t['title']:22s} {t['status']:6s} asked {t['asked']}x  {t['notes']}")
    if call["result"]:
        print("\nStored result (save_result tool call):")
        print(json.dumps(call["result"], ensure_ascii=False, indent=2))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--persona", default="lukas", choices=list(PERSONAS))
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    call = await run_call(args.persona)
    print_report(call)
    with wave.open(str(OUT / "e2e_agent_audio.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TTS_RATE)
        w.writeframes(call["_audio"])


if __name__ == "__main__":
    asyncio.run(main())
