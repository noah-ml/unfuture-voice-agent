# Design: Mila – browser voice agent for startup first calls (as built, branch `v2`)

Written with the `system-design` skills (proyecto26/system-design-skills, MIT) as an **as-built** document: every
number comes from a measurement in `docs/DECISIONS.md` (D1–D51) or is marked as an estimate.
Diagram: [`voice-agent-architecture.html`](voice-agent-architecture.html) (open in a browser; PNG/PDF export).

## 1. Problem & scope
**Functional**
- A founder talks to "Mila" in the browser; she runs a first call over a question catalogue (default 6 topics: team,
  product, traction, market, funding need, round), follows up **exactly once** on vague answers, never repeats a
  closed topic, summarises and says goodbye.
- Live transcript + topic checklist; stop at any time; structured result stored (tool call `save_result`).
- History of past calls with timestamps, transcript, result, response-time chart; ≥ 2 settings (name, Sie/Du,
  language DE/EN, voice, patience, catalogue).

**Non-functional**
- **Latency:** founder's last word → Mila's first sound **< 2 s** (requirement 1–2 s). Natural voice, barge-in.
- Robust in a real room (pauses, noise, late end-of-speech signals); never stall; store the call even on disconnect.
- Cost visible per call; keys only on the server.

**Out of scope (deliberately):** multi-tenant accounts/auth, audio recording storage, telephony (PSTN), search over
calls, horizontal scaling (see §8 for what it would take).

**Assumptions:** one user/team running it locally (PC or MacBook); 1–3 concurrent calls; German first, English option.

## 2. Scale estimates
Per call (measured): ~5–7 min, ~11–16 founder turns, cost **$0.20–0.26** (D46 runs: analyst ~40 %, voice ~30 %).

| Quantity | Per call | 1 concurrent | 10 concurrent | 100 concurrent |
|---|---|---|---|---|
| Mic upstream (16 kHz × 16 bit, continuous) | 256 kbit/s | 0.26 Mbit/s | 2.6 Mbit/s | 26 Mbit/s |
| Voice downstream (24 kHz × 16 bit, ~45 % of time) | ~170 kbit/s avg | 0.17 Mbit/s | 1.7 Mbit/s | 17 Mbit/s |
| Claude requests (≈12 replies + 12 end checks + 12 analyst + 1 result ≈ 37) | ≈ 0.09 req/s | 0.09 | 0.9 req/s | **9 req/s** |
| Sonnet input tokens (analyst re-reads transcript, est. ~40–50k/call) | ~7k/min | 7k/min | 70k/min | **~600k/min** |
| Concurrent streams: STT / TTS | 1 / ≤1 | 1 / 1 | 10 / ≤10 | **100 / ≤100** |
| Storage (transcript + result + JSON, est.) | ~30 KB | – | – | ~25 MB/h at 850 calls/h |
| Cost | $0.23 | ~$2/h | ~$20/h | **~$200/h** |

**What the numbers force:** CPU, bandwidth and storage are trivial at every row. The forcing constraints are
(a) the **latency budget** (every hop in the hot path counts) and (b) **external provider limits** at 10–100×:
concurrent TTS/STT streams per plan and Claude tokens per minute. So the design optimises the hot path and,
for growth, budgets provider capacity rather than servers.

Latency budget (measured, browser calls D46–D51): pause detection 0.6–0.9 s · Claude first sentence ~0.65 s ·
voice 0.14–0.3 s · **total 1.6–2.1 s, median ~1.7 s**.

## 3. API (entry points)
**WebSocket `/ws`** – one call per connection.
- Client → server: binary **PCM16 mono 16 kHz**, 50 ms frames (AudioWorklet); JSON `{"type":"start"|"stop"|"playback_idle"}`.
- Server → client: binary **PCM16 24 kHz** (Mila's voice); JSON events `hello{version,voice}`, `status{state}`,
  `user_interim/user_final{text}`, `agent{text,turn}`, `latency{total,endpointing,llm,tts,held}`, `state{topics}`,
  `interrupt`, `result{result,call_id,cost,topics}`, `error{text}`, `ended`.
- Version check: `hello.version` ≠ page version → the page reloads (no old tab against a new server).

**REST** – `GET /api/calls` (list, newest first) · `GET|DELETE /api/calls/{id}` · `GET|PUT /api/settings`
(Pydantic-validated, 422 with field messages). Idempotency: stop/finalise runs **exactly once** per call
(`final_task`), so double "stop" or tab-close + stop store one call.

## 4. High-level design
See the diagram. Two paths inside one FastAPI process (asyncio), one `CallSession` per WebSocket:

- **Browser (React, `web/` → `static/ui`)** – mic worklet, gap-free playback queue, analysers driving the beUI orb;
  *satisfies: visible transcript, start/stop, natural UX.*
- **CallSession** – turn assembly (Deepgram words → one founder message), barge-in (≥ 2 words), watchdog (never
  stall), latency + cost meter; *satisfies: < 2 s, robustness.*
- **Fast path (speaks):** Deepgram nova-3 streaming STT (endpointing 250 ms + `Finalize` after confirmed silence, D37)
  → **semantic end check** (Haiku, parallel, D46) → **Claude Haiku 5.5** streamed, cut into sentences (first clause
  after 4 words) → **ElevenLabs Maya** `eleven_v4_turbo` streaming (connection pre-warmed while Claude thinks) →
  browser. *Satisfies the latency budget in §2.*
- **Slow path (thinks):** after every reply a background **analyst (Claude Sonnet 5.5, structured output)** updates
  the topic state; **code rules** (`interview.py`) count questions, close topics and write the per-turn briefing
  (current topic, allowed follow-up, taboo list). At the end **`save_result`** (strict tool call) runs in parallel to
  the goodbye. *Satisfies: follow up once, no repetition, structured result.*
- **SQLite** (`calls`, `messages`, `settings`) + JSON fallback file; *satisfies: history with timestamps.*
- **Phoenix tracing (optional, D44)** – OpenInference spans per Claude call + one span per turn; off by default.

## 5. Data model
SQLite, because one local user, relational history and zero ops. `calls(id PK, started_at, ended_at, end_reason,
startup, topics_clear/total, avg/max_latency, settings JSON, interview JSON, result JSON, latencies JSON, usage JSON,
cost_usd)` · `messages(call_id FK ON DELETE CASCADE, seq, role, text, at; PK(call_id, seq))` ·
`settings(key PK, value JSON)`. Access paths: list by `started_at` desc, get by id. Writes happen once per call
(`asyncio.to_thread`, never blocks audio). Small additive migrations at start.

## 6. Key decisions & trade-offs

| Decision | Solves | Worsens | Change it when… |
|---|---|---|---|
| **Cascade STT → LLM → TTS** (not speech-to-speech) | Full control: transcript, rules, German voice choice, swap any part | 3 network hops in the hot path (~1.7 s) | A speech-to-speech model gives < 1 s **and** tool/rule control in German |
| **Fast path / slow path** (Haiku speaks, Sonnet analyses async, D6) | Speed + reliable interview logic | Briefing can lag one turn behind | Analyst p90 > founder turn gap, or repeats > 5 % of turns in evals |
| **Interview rules in code**, not in the prompt (D15, D40, D41) | Deterministic "follow up once / never repeat" | Rigid; every new rule = code | Catalogue needs conditional logic per customer |
| **Semantic end check** before speaking (D46) | Interruptions 29 → 14 (rambling founder), no early ends | +1 Haiku call/turn; ~17 % of finished answers held (≤ 1 s later) | A turn-detection model (e.g. Deepgram Flux) beats 83 % accuracy at equal latency |
| **ElevenLabs Maya + automatic Deepgram fallback** (D24, D51) | Natural voice, survives TTS outage | Cost, plan concurrency limit | TTS concurrency limit or > $0.10 voice cost per call |
| **One process, in-memory sessions, SQLite** | Simplicity, zero ops, fast | No horizontal scale, process = SPOF, single writer | > ~20 concurrent calls, a second machine, or HA needed |
| **WebSocket + raw PCM** (not WebRTC) | Simple, debuggable, no media server | No jitter buffer / packet-loss handling over bad networks | Users on mobile/remote networks; deployment beyond localhost |
| **Prompt style from humanizer patterns, measured** (D45, D50) | Human-sounding 3.18 → 3.87/5, AI-pattern-free 8 → 54 of 87 | Opener "Verstehe" frequent in single-turn tests | Judge calibration against human labels disagrees > 20 % |

**Breaking point:** the external providers in the hot path – their concurrency and rate limits, not our server.

## 7. Failure modes & degradation (as built)

| Fails | What happens | User experience |
|---|---|---|
| ElevenLabs (quota, outage, bad key) | Per-sentence switch to Deepgram Aura-2 (+ tempo stretch) | Different voice, call continues |
| Deepgram STT slow / no end signal | `Finalize` after confirmed silence; watchdog closes the turn and answers after 2 s | Slightly later answer, never a stall |
| Network blip (20 s DNS outage, D34) | Watchdog retries; call stored as `disconnected` | Error banner, history keeps the call |
| Claude reply error | Error event, call stays alive; SDK retries | One missing answer |
| Sonnet refusal / overload | Server-side fallback model (`fallbacks: "default"`) | None |
| Analyst slow / failed | Briefing from older state; code caps questions (max 2 per topic) | Possibly one extra question |
| End check slow (> 0.4 s extra) / error | Counts as "done" – never blocks | Same as without the check |
| SQLite write fails | JSON fallback file, imported at next start (D27) | None |
| Tab closed mid-call | Finalised as `disconnected`, result still built | Call appears in history |
| Phoenix down | Batch exporter drops spans | None |
| **Server process crash** | **All running calls drop (SPOF)** | Call lost – accepted for single-user local use |

Coverage sweep: **media** – audio not stored (out of scope); **IDs** – SQLite autoincrement (UUIDv7 at scale);
**search** – none, history by date; **logs** – per-turn latency + cost stored with each call, stdout logs, optional
traces; **SLOs** – proposed: p90 first sound < 2 s, ≥ 95 % of calls end with a stored result.

## 8. Scale evolution
**Today (1–3 concurrent, local):** right-sized. Current bottleneck = latency, not capacity.

**10× (10–30 concurrent, a team on one server):**
- Deploy behind **HTTPS/WSS** (browsers allow the mic only on secure origins except localhost) + simple auth.
- **Per-user settings** (today one global settings row; the eval harness already needed a lock to avoid conflicts).
- **Provider budgets:** check ElevenLabs plan concurrency and Anthropic rate tier; when the TTS limit is hit, start the
  call with the Deepgram voice instead of queueing (latency beats voice choice).
- Process and SQLite (WAL) still fine; watch the event loop lag (one CPU core runs all audio paths).
- *Signal:* p90 first sound creeps over 2 s, or 429s from a provider.

**100× (100–300 concurrent):**
- **N stateless app instances** behind an L7 load balancer with WebSocket support. A call lives in one process's
  memory for its whole life – no shared session store needed; sticky = the connection itself.
- **Postgres** instead of SQLite (shared history, concurrent writers); JSONB for result/settings; index on
  `(user_id, started_at desc)`.
- **Shared rate limiter** (token bucket in Redis) per provider with **priorities**: reply > end check > analyst >
  result. Degradation ladder under pressure: analyst every 2nd turn → analyst on Haiku → no end check.
- **Observability:** OTel collector → hosted backend; SLO alerts on p90 latency, provider error rate, calls without
  result; cost dashboard (~$200/h at 100 concurrent).
- Region placement close to the providers' endpoints (each hop's RTT is in the latency budget).

**1000×:** enterprise contracts or self-hosted STT/TTS, a WebRTC media layer for unreliable networks, and a
re-evaluation of speech-to-speech models.

## 9. Open questions
- Human calibration of the LLM judge (~20 labelled replies) before trusting small score differences.
- Real-room accuracy of the end check (measured offline 83 %, calls with a TTS founder).
- STT mis-hearings flow into the stored result ("CIO" vs CEO) – correct names via a glossary/keyterms?

---
### Validation
- [x] Every row in §6 has a non-empty "Worsens" and a concrete trigger.
- [x] §2 estimates carry units and assumptions (measured vs. estimated marked).
- [x] §7 names a degradation path per critical dependency.
- [x] Each component in §4 ties to a requirement or number.
- [x] Coverage sweep: media / IDs / search / logs / SLOs addressed or deferred.

**Score (quality bar):** strong on latency reasoning, failure handling and measured trade-offs. **Weakest
dimension:** scale-out – single process and global settings; the first move at 10× is HTTPS + per-user settings +
provider budgets, at 100× multiple instances with a shared, prioritised rate limiter.
