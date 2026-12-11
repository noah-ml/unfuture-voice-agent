<h1 align="center">Mila</h1>

<p align="center">
  A browser voice agent that runs the first call with startup founders.<br>
  It listens, asks about six topics, follows up once when an answer stays vague, and saves a structured summary.
</p>

<p align="center">
  <img src="docs/images/start-dark.png" alt="Mila start screen with the voice orb" width="900">
</p>

<p align="center">
  <b>~1.7 s</b> median from the founder's last word to Mila's first sound &nbsp;·&nbsp;
  <b>116</b> automated tests &nbsp;·&nbsp;
  <b>German and English</b> calls &nbsp;·&nbsp;
  cost metered per call
</p>

---

## The call

<p align="center">
  <img src="docs/images/conversation-dark.png" alt="Live call: transcript, topic chips and the speaking orb" width="900">
</p>

The founder talks in the browser and Mila answers with her voice. The chips above the transcript show which of the
six topics (team, product, traction, market, funding need, planned round) are settled, vague or still open. When the
call ends, Mila sums up and stores the result.

<table>
  <tr>
    <td width="68%"><img src="docs/images/history-dark.png" alt="Call history with result, response-time chart and topic state"></td>
    <td width="32%"><img src="docs/images/conversation-phone-dark.png" alt="The call on a phone"></td>
  </tr>
  <tr>
    <td>Every call lands in the history: result, open points, transcript, final topic state and a response-time
    chart that splits each answer into turn detection, Claude and voice.</td>
    <td>The same call on a phone.</td>
  </tr>
</table>

## How it works

Two paths run side by side, so speaking never waits for thinking.

**Fast path, speaks.** Browser microphone → Deepgram Nova-3 streaming speech-to-text → Claude Haiku → ElevenLabs
text-to-speech (Deepgram Aura-2 as fallback) → browser. Everything streams: the first sentence is spoken while Claude
is still writing the rest. A semantic end-of-turn check decides whether the founder is done or only pausing.

**Slow path, thinks.** After every answer, Claude Sonnet updates the topic checklist through structured output in the
background. At the end it calls the `save_result` tool, in parallel with the goodbye.

<p align="center">
  <img src="docs/images/architecture.png" alt="Architecture: browser, FastAPI server with CallSession, Deepgram, Claude Haiku and Sonnet, ElevenLabs, SQLite" width="900">
</p>

The full system design, including what breaks first at 10x and 100x load, is in
[`docs/design/voice-agent.md`](docs/design/voice-agent.md). Every design choice and its trade-off is logged in
[`docs/DECISIONS.md`](docs/DECISIONS.md).

## How it is tested

| Layer | What runs |
|---|---|
| Unit | `pytest`: sentence splitting, turn detection, tempo, interview rules, TTS, watchdog, storage, settings, cost |
| End to end | `scripts/e2e_call.py`: Claude Haiku plays a founder from a fact sheet, its answers are spoken and streamed into the WebSocket, and a deliberately vague answer checks that Mila follows up exactly once |
| Browser | `scripts/browser_test.py`: real Chrome with a fake microphone, driven over the DevTools protocol, with screenshots |
| Quality | `scripts/eval_calls.py`: five founder personas as a Phoenix experiment; latency (median, p90, share under 2 s), topic coverage and an LLM judge |
| Latency | `scripts/bench_latency.py`: time to first token, first sentence and first audio byte |
| Deploy | `scripts/d1_smoke.py`: smoke test against the real Cloudflare D1 before every deploy |

## Built with

| Area | Stack |
|---|---|
| Server | Python, FastAPI, uvicorn, asyncio, aiohttp, Pydantic, SQLite, Cloudflare D1 |
| Voice and models | Deepgram Nova-3 speech-to-text, Claude Haiku and Claude Sonnet (Anthropic SDK), ElevenLabs text-to-speech with Deepgram Aura-2 as fallback, audiotsm (WSOLA tempo), NumPy |
| Interface | Figma (UX design), React, Vite, Tailwind CSS, Motion, the beUI voice orb |
| Testing and evals | pytest, pytest-asyncio, Chrome DevTools Protocol, Arize Phoenix with OpenInference tracing, LLM judge |
| Deploy | Docker, Render, Cloudflare D1, Cloudflare Containers |

The interface was designed in Figma: the call screen, the topic chips, the history and the settings, which the
React UI then implements.

I built it with Claude Code and these skills:

- [pstack](https://github.com/cursor/plugins/tree/main/pstack): the workflow layer for planning, reviewing and
  verifying changes.
- [humanizer](https://github.com/blader/humanizer) (MIT): its patterns for natural language became Mila's speaking
  rules and the criteria of the LLM judge. Measured on the same test set, the human-sounding score rose from 3.18 to
  3.87 out of 5 (decisions D45 and D50).
- [system-design and architecture-diagram](https://github.com/proyecto26/system-design-skills) (MIT): the as-built
  design document and the architecture diagram above.
- dataviz: its validator checked the colours of the response-time chart.

Evals run in [Arize Phoenix](https://github.com/Arize-ai/phoenix): every call is traced with OpenInference, and the
five founder personas run as a Phoenix experiment with code evaluators and an LLM judge.

## Run it

Python 3.10+ and API keys for Anthropic and Deepgram (ElevenLabs optional).

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt     # macOS: bash setup-mac.sh
cp .env.example .env                                            # add your keys
.venv/Scripts/python -m uvicorn app.main:app --port 8000        # macOS: bash start-mac.sh
```

Open `http://127.0.0.1:8000` in Chrome, press **Gespräch starten** and allow the microphone. Headphones stop Mila
from hearing herself. Language, form of address, voice, patience and the topic catalogue live under
**Einstellungen**.

```bash
.venv/Scripts/python -m pytest                       # unit tests
.venv/Scripts/python scripts/e2e_call.py             # full simulated call against the running server
.venv/Scripts/python scripts/browser_test.py         # real Chrome, fake microphone
SCHEME=dark SCALE=2 .venv/Scripts/python scripts/ui_screens.py   # the screenshots in this README, no API cost
```

**Deploy.** The `Dockerfile` runs on Render with Cloudflare D1 as storage (`STORAGE_BACKEND=d1`), and `cloudflare/`
holds a Cloudflare Containers setup. In the cloud a password gate (`APP_PASSWORD`) and cost limits
(`MAX_CONCURRENT_CALLS`, `DAILY_BUDGET_USD`, `MAX_CALL_MINUTES`) are on. See `.env.example`.

## Layout

| Path | Role |
|---|---|
| `app/main.py` | FastAPI server: page, history and settings API, one WebSocket per call |
| `app/session.py` | One call: ear → brain → mouth, barge-in, latency and cost meter, background analyst |
| `app/stt.py` · `app/llm.py` · `app/tts.py` | Deepgram streaming and turn detection · Claude streaming split into sentences · voice providers and tempo |
| `app/interview.py` · `app/analyst.py` | Topic checklist and interview rules · structured-output analyst and `save_result` tool |
| `app/storage.py` · `app/d1.py` | SQLite locally, Cloudflare D1 in the cloud, JSON fallback |
| `web/` | React UI (`npm install && npm run build` → `static/ui/`) |
| `scripts/` | Benchmarks, end-to-end, browser and eval runs |
| `docs/` | Plan, decision log, system design and architecture diagram |

The voice orb is adapted from [beUI](web/LICENSE-beui.md) (MIT).

<sub>Built for the unfuture Advisory coding challenge. The interface speaks German; calls run in German or English.</sub>
