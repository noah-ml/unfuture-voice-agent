"""End-to-end test without a microphone: a synthetic founder talks to the running server.

1. Deepgram TTS (male voice "Julius") speaks the founder's lines -> 16 kHz PCM, like a microphone.
2. The script connects to ws://127.0.0.1:8000/ws like the browser does and streams that audio in
   real time (50 ms pieces), with silence in between, and simulates playback of the agent's audio.
3. It prints the transcript + latency per turn and saves the agent's audio as WAV.

Run (server must be running):  .venv\\Scripts\\python scripts\\e2e_call.py
"""
import asyncio
import json
import os
import time
import wave
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "scripts" / "results"
load_dotenv(ROOT / ".env")

SERVER = "ws://127.0.0.1:8000/ws"
MIC_RATE, TTS_RATE = 16000, 24000
PIECE = 800  # samples = 50 ms
FOUNDER_LINES = [
    "Hallo! Wir sind Greenloop aus Zürich. Wir bauen eine Software für Kantinen, die Lebensmittelabfälle "
    "mit einer Kamera misst und dann zeigt, wo man weniger einkaufen kann.",
    "Wir sind zu dritt. Ich bin Informatiker, meine Mitgründerin kommt aus der Gastronomie, "
    "und unser CTO hat vorher fünf Jahre an Bilderkennung gearbeitet.",
    "Wir haben drei Pilotkunden, zwei Spitäler und eine Uni-Mensa. Bezahlt wird noch nichts, "
    "die Piloten laufen seit Mai.",
    "Wir wollen achthunderttausend Franken aufnehmen, als Pre-Seed, am liebsten bis Ende März.",
]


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
        self.turn_done = asyncio.Event()

    async def mic(self):
        """Sends 50 ms of audio every 50 ms: founder speech if queued, otherwise silence."""
        next_t = time.perf_counter()
        silence = bytes(PIECE * 2)
        while True:
            if self.outgoing:
                piece, self.outgoing = bytes(self.outgoing[:PIECE * 2]), self.outgoing[PIECE * 2:]
                piece = piece.ljust(PIECE * 2, b"\0")
            else:
                piece = silence
            await self.ws.send_bytes(piece)
            if self.playing and time.perf_counter() >= self.play_until:
                self.playing = False
                await self.ws.send_str(json.dumps({"type": "playback_idle"}))
                self.turn_done.set()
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
                if ev["type"] in ("user_final", "agent", "latency", "error", "interrupt"):
                    print("  ", fmt(ev))
                if ev["type"] == "ended":
                    return


def fmt(ev: dict) -> str:
    if ev["type"] == "latency":
        return (f"[latency] total {ev['total']:.2f}s = pause {ev['endpointing']:.2f} + "
                f"claude {ev['llm']:.2f} (first token {ev['llm_first_token']:.2f}) + voice {ev['tts']:.2f} "
                f"| warm-up ready: {ev['warm_ready']} | turn ended via {ev['turn_end_via']}")
    if ev["type"] == "user_final":
        return f"FOUNDER: {ev['text']}"
    if ev["type"] == "agent":
        return f"AGENT:   {ev['text']}"
    return f"[{ev['type']}] {ev.get('text', '')}"


async def wait_until_agent_finished(browser: FakeBrowser, timeout=30.0):
    """Agent turn is over when its audio has 'played' and no new audio follows for a moment."""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        browser.turn_done.clear()
        await asyncio.wait_for(browser.turn_done.wait(), timeout=deadline - time.perf_counter())
        await asyncio.sleep(0.8)
        if not browser.playing:
            return
    raise TimeoutError("agent did not finish speaking")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with aiohttp.ClientSession() as http:
        print("Generating founder audio ...")
        lines = [await founder_audio(http, t) for t in FOUNDER_LINES]
        async with http.ws_connect(SERVER) as ws:
            browser = FakeBrowser(ws)
            await ws.send_str(json.dumps({"type": "start"}))
            tasks = [asyncio.create_task(browser.mic()), asyncio.create_task(browser.receive())]
            print("Call started")
            await wait_until_agent_finished(browser)              # greeting
            for audio in lines:
                browser.outgoing += audio
                await wait_until_agent_finished(browser)
            await ws.send_str(json.dumps({"type": "stop"}))
            await asyncio.wait_for(tasks[1], timeout=10)
            tasks[0].cancel()

    latencies = [e for e in browser.events if e["type"] == "latency"]
    errors = [e for e in browser.events if e["type"] == "error"]
    print(f"\nTurns answered: {len(latencies)} / {len(FOUNDER_LINES)} | errors: {len(errors)}")
    if latencies:
        print("Total latency per turn: " + ", ".join(f"{e['total']:.2f}s" for e in latencies))
    wav = OUT / "e2e_agent_audio.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TTS_RATE)
        w.writeframes(bytes(browser.agent_audio))
    print(f"Agent audio saved: {wav}")


if __name__ == "__main__":
    asyncio.run(main())
