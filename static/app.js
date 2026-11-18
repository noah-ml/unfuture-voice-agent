// Browser side of the call: microphone -> server, server audio -> speakers, events -> transcript + checklist.
const $ = (sel) => document.querySelector(sel);

const STATUS_TEXT = {
  idle: "Bereit", connecting: "Verbinde …", listening: "Hört zu", thinking: "Denkt nach",
  speaking: "Spricht", saving: "Speichert Ergebnis …", ended: "Beendet",
};
const TOPIC_STATUS = { open: "offen", vague: "vage", clear: "geklärt" };
const DEFAULT_TOPICS = ["Team", "Produkt & Stand", "Traktion", "Markt & Wettbewerb", "Finanzierungsbedarf", "Geplante Runde"]
  .map((title) => ({ title, status: "open", notes: "", asked: 0, closed: false }));
const TTS_SAMPLE_RATE = 24000;
const PAGE_VERSION = document.body.dataset.version;  // code version this page was delivered with

const call = {
  ws: null, ctx: null, stream: null, mic: null, running: false, stopTimer: null,
  nextTime: 0, sources: new Set(),       // audio playback queue
  agentMsg: null, agentTurn: -1, userMsg: null,
  outAnalyser: null, inAnalyser: null, waveFrame: 0,   // the dock's wave: Mila's voice / the microphone
};

let view = "call";   // which view is shown: "call" | "history" | "settings"
const setup = { current: null, defaults: null };   // settings from the server (current + standard)

renderTopics(DEFAULT_TOPICS);
$("#call").addEventListener("click", () => (call.running ? stopCall() : startCall()));
$("#history-btn").addEventListener("click", () => showView(view === "history" ? "call" : "history"));
$("#settings-btn").addEventListener("click", () => showView(view === "settings" ? "call" : "settings"));
$("#setup-change").addEventListener("click", () => showView("settings"));
loadSettings();

// ---------- views: live call, history, settings ----------
function showView(next) {
  view = next;
  $(".stage").hidden = next !== "call";
  $(".bottom").hidden = next !== "call";
  $("#history").hidden = next !== "history";
  $("#settings").hidden = next !== "settings";
  $("#history-btn").setAttribute("aria-pressed", String(next === "history"));
  $("#settings-btn").setAttribute("aria-pressed", String(next === "settings"));
  $("#history-label").textContent = next === "history" ? "Zum Gespräch" : "Verlauf";
  if (next === "history") loadCallList();
  if (next === "settings" && setup.current) fillSettingsForm(setup.current);
}

// ---------- start / stop ----------
async function startCall() {
  setButton("busy", "Verbinde …");
  setStatus("connecting");
  hideError();
  try {
    call.ctx = new AudioContext();  // must be created inside a click (browser autoplay rules)
    call.outAnalyser = makeAnalyser(call.ctx);   // Mila's voice passes through it on the way to the speakers
    call.outAnalyser.connect(call.ctx.destination);
    await call.ctx.audioWorklet.addModule(`/static/mic-worklet.js?v=${PAGE_VERSION}`);
    call.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
  } catch (err) {
    showError("Kein Mikrofonzugriff: " + err.message);
    cleanup();
    return;
  }

  // microphone -> worklet (16 kHz pieces) -> muted output (the graph must end somewhere to keep running)
  const source = call.ctx.createMediaStreamSource(call.stream);
  call.mic = new AudioWorkletNode(call.ctx, "mic-processor");
  const mute = call.ctx.createGain();
  mute.gain.value = 0;
  source.connect(call.mic).connect(mute).connect(call.ctx.destination);
  call.inAnalyser = makeAnalyser(call.ctx);       // microphone level for the wave (ends in the muted output too)
  source.connect(call.inAnalyser).connect(mute);

  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.binaryType = "arraybuffer";
  call.ws = ws;
  ws.onopen = () => {
    ws.send(JSON.stringify({ type: "start" }));
    call.running = true;
    clearTranscript();
    renderTopics(startTopics());
    setButton("stop", "Gespräch beenden");
    startWave();
  };
  call.mic.port.onmessage = (e) => {
    if (call.running && ws.readyState === WebSocket.OPEN) ws.send(e.data);
  };
  ws.onmessage = (e) => (typeof e.data === "string" ? onEvent(JSON.parse(e.data)) : playAudio(e.data));
  ws.onerror = () => showError("Verbindung zum Server fehlgeschlagen. Läuft der Server?");
  ws.onclose = () => {
    if (call.ws) { cleanup(); setStatus("ended"); }
  };
}

// Stop button: stop listening and speaking at once, but keep the connection open until the
// server has stored the result and sent it back ("result", then "ended").
function stopCall() {
  if (!call.ws || call.ws.readyState !== WebSocket.OPEN) { cleanup(); setStatus("ended"); return; }
  call.ws.send(JSON.stringify({ type: "stop" }));
  call.running = false;
  stopMic();
  stopPlayback();
  setButton("busy", "Ergebnis wird erstellt …");
  setStatus("saving");
  call.stopTimer = setTimeout(() => { cleanup(); setStatus("ended"); }, 35000);
}

function stopMic() {
  if (call.stream) call.stream.getTracks().forEach((t) => t.stop());
  if (call.mic) call.mic.port.onmessage = null;
}

function cleanup() {
  call.running = false;
  clearTimeout(call.stopTimer);
  stopPlayback();
  stopMic();
  const ws = call.ws;
  call.ws = null;
  if (ws && ws.readyState <= WebSocket.OPEN) ws.close();
  stopWave();
  if (call.ctx) call.ctx.close();
  Object.assign(call, { ctx: null, stream: null, mic: null, agentMsg: null, userMsg: null, agentTurn: -1,
                        outAnalyser: null, inAnalyser: null });
  setButton("start", "Neues Gespräch starten");
}

// ---------- server events ----------
function onEvent(ev) {
  switch (ev.type) {
    case "hello":
      // An old browser tab talking to a newer server would show old behaviour: reload instead.
      if (ev.version !== PAGE_VERSION) {
        showError("Es gibt eine neue Version – die Seite wird neu geladen …");
        cleanup();
        setTimeout(() => location.reload(), 1000);
      }
      $("#voice").textContent = ev.voice ? ` · Stimme: ${ev.voice}` : "";
      break;
    case "voice": $("#voice").textContent = ` · Stimme: ${ev.voice}`; break;
    case "status": setStatus(ev.state); break;
    case "user_interim": showUser(ev.text, true); break;
    case "user_final": showUser(ev.text, false); call.agentMsg = null; break;
    case "agent": showAgent(ev.text, ev.turn); break;
    case "latency": break;   // response times are shown in the history, not on the main page (Noah, 16.11.)
    case "state": renderTopics(ev.topics); break;
    case "result": renderTopics(ev.topics); showResult(ev.result, ev.call_id, ev.cost); break;
    case "interrupt":
      stopPlayback();
      if (call.agentMsg) call.agentMsg.classList.add("cut");
      break;
    case "error": showError(ev.text); break;
    case "ended": cleanup(); setStatus("ended"); break;
  }
}

// ---------- audio playback ----------
function playAudio(buffer) {
  const ctx = call.ctx;
  if (!ctx || buffer.byteLength < 2) return;
  const pcm = new Int16Array(buffer);
  const audio = ctx.createBuffer(1, pcm.length, TTS_SAMPLE_RATE);  // browser resamples to the device rate
  const channel = audio.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) channel[i] = pcm[i] / 32768;

  const node = ctx.createBufferSource();
  node.buffer = audio;
  node.connect(call.outAnalyser || ctx.destination);   // through the analyser, so the wave follows her voice
  // queue the pieces back to back; after a pause start 30 ms ahead to absorb network jitter
  if (call.nextTime < ctx.currentTime + 0.01) call.nextTime = ctx.currentTime + 0.03;
  node.start(call.nextTime);
  call.nextTime += audio.duration;
  call.sources.add(node);
  node.onended = () => {
    call.sources.delete(node);
    if (call.sources.size === 0) send({ type: "playback_idle" });
  };
}

function stopPlayback() {
  for (const node of call.sources) {
    node.onended = null;
    try { node.stop(); } catch (_) { /* already stopped */ }
  }
  call.sources.clear();
  call.nextTime = 0;
}

function send(event) {
  if (call.ws && call.ws.readyState === WebSocket.OPEN) call.ws.send(JSON.stringify(event));
}

// ---------- transcript ----------
function clearTranscript() {
  $("#transcript").innerHTML = "";
}

// one speech bubble; used live (#transcript) and for past calls (history view)
function addMessage(role, container = $("#transcript"), who = role === "agent" ? $("#agent-name").textContent : founderLabel()) {
  const msg = document.createElement("div");
  msg.className = `msg ${role}`;
  msg.dataset.initial = (who || "?").trim().charAt(0).toUpperCase();   // avatar letter (CSS ::before)
  msg.innerHTML = `<div class="who"></div><div class="bubble"></div><div class="meta"></div>`;
  msg.querySelector(".who").textContent = who;
  container.appendChild(msg);
  return msg;
}

function showUser(text, interim) {
  if (!call.userMsg) call.userMsg = addMessage("user");
  call.userMsg.classList.toggle("interim", interim);
  call.userMsg.querySelector(".bubble").textContent = text;
  if (!interim) call.userMsg = null;
  scrollDown();
}

function showAgent(sentence, turn) {
  if (!call.agentMsg || call.agentTurn !== turn) {
    for (const m of document.querySelectorAll("#transcript .msg.agent.current")) m.classList.remove("current");
    call.agentMsg = addMessage("agent");
    call.agentMsg.classList.add("current");   // the newest reply gets the accent avatar
    call.agentTurn = turn;
  }
  const bubble = call.agentMsg.querySelector(".bubble");
  bubble.textContent = (bubble.textContent + " " + sentence).trim();
  scrollDown();
}

// ---------- the dock's wave: follows Mila's real voice, else the founder's microphone ----------
// An AnalyserNode measures the loudness per frequency band of the audio passing through it. Each frame the bars
// take those values: the centre bars the low voice frequencies, the outer ones the higher ones (a mirrored shape).
const WAVE = $(".wave");
const WAVE_BARS = Array.from({ length: 24 }, () => WAVE.appendChild(document.createElement("i")));
const WAVE_MID = (WAVE_BARS.length - 1) / 2;
const DOCK_GLOW = $(".dock-glow");
const WAVE_FRAME_MS = 33;   // ~30 updates per second are smooth enough (CSS eases between them) and cost half
const REDUCED_MOTION = matchMedia("(prefers-reduced-motion: reduce)");
restWave();

function makeAnalyser(ctx) {
  const a = ctx.createAnalyser();
  a.fftSize = 256;                 // 128 bands of ~190 Hz; a voice lives in the first ~20
  a.smoothingTimeConstant = 0.8;   // calm movement instead of flicker
  a.minDecibels = -90;
  a.maxDecibels = -20;
  return a;
}

function restWave() {   // quiet silhouette while nobody talks
  WAVE_BARS.forEach((bar, i) => {
    bar.style.transform = `scaleY(${(0.1 + 0.14 * (1 - Math.abs(i - WAVE_MID) / WAVE_MID)).toFixed(3)})`;
  });
  delete WAVE.dataset.source;
  DOCK_GLOW.style.opacity = "0";
  window.orbLevels = { input: 0, output: 0 };   // orb at rest too
}

function startWave() {
  if (call.waveFrame || REDUCED_MOTION.matches || !call.outAnalyser || !call.inAnalyser) return;
  const out = new Uint8Array(call.outAnalyser.frequencyBinCount);
  const mic = new Uint8Array(call.inAnalyser.frequencyBinCount);
  let last = 0;
  const frame = (now) => {
    call.waveFrame = requestAnimationFrame(frame);
    if (now - last < WAVE_FRAME_MS) return;
    last = now;
    call.outAnalyser.getByteFrequencyData(out);
    call.inAnalyser.getByteFrequencyData(mic);
    const agentLevel = voiceLevel(out);
    const agent = agentLevel > 4;                         // Mila's audio is playing
    const bins = agent ? out : mic;
    WAVE.dataset.source = agent ? "agent" : "founder";
    WAVE_BARS.forEach((bar, i) => {
      const k = Math.abs(i - WAVE_MID);                   // 0 in the centre
      const v = bins[2 + Math.round(k * 1.6)] / 255;      // centre: ~380 Hz, edges: ~3.8 kHz
      bar.style.transform = `scaleY(${(0.1 + 0.9 * v * (1 - k / (WAVE_MID * 2.4))).toFixed(3)})`;
    });
    // the dock glows with her loudness (0.3 when she speaks softly, 1 when loud) - it "breathes" with the voice
    window.orbLevels = { input: agent ? 0 : Math.min(1, voiceLevel(mic) / 120), output: Math.min(1, agentLevel / 120) };
    DOCK_GLOW.style.opacity = agent ? (0.3 + 0.7 * Math.min(1, agentLevel / 120)).toFixed(2) : "0";
  };
  call.waveFrame = requestAnimationFrame(frame);
}

function stopWave() {
  cancelAnimationFrame(call.waveFrame);
  call.waveFrame = 0;
  restWave();
}

function voiceLevel(bins) {   // average loudness of the voice range
  let sum = 0;
  for (let i = 1; i <= 24; i++) sum += bins[i];
  return sum / 24;
}

function scrollDown() {
  const t = $("#transcript");
  t.scrollTop = t.scrollHeight;
}

// ---------- live checklist ----------
function renderTopics(topics, list = $("#topic-list")) {
  list.innerHTML = "";
  for (const t of topics) {
    const li = document.createElement("li");
    li.className = "topic";
    li.dataset.status = t.status;
    const icon = t.status === "clear" ? "✓" : t.status === "vague" ? "~" : "";
    let tag = TOPIC_STATUS[t.status];
    if (t.status === "vague" && t.closed) tag += " · nachgehakt";
    li.innerHTML = `<span class="ico"></span><div><div class="name"><span class="t"></span><span class="tag"></span></div><div class="notes"></div></div>`;
    li.querySelector(".ico").textContent = icon;
    li.querySelector(".t").textContent = t.title;
    li.querySelector(".tag").textContent = tag;
    li.querySelector(".notes").textContent = t.notes || "";
    list.appendChild(li);
  }
  if (list.id === "topic-list") {   // live view: "2 von 6 Themen geklärt" under the steps
    const clear = topics.filter((t) => t.status === "clear").length;
    $("#topic-progress").textContent = `${clear} von ${topics.length} Themen geklärt`;
  }
}

// ---------- result card ----------
const RESULT_FIELDS = [
  ["team", "Team"], ["product", "Produkt"], ["traction", "Traktion"], ["market", "Markt & Wettbewerb"],
  ["funding_need", "Finanzierungsbedarf"], ["round", "Runde"], ["further_topics", "Weitere Themen"],
  ["next_step", "Nächster Schritt"],
];
const NO_VALUE = new Set(["", "keine", "Keine", "keine."]);   // e.g. "Weitere Themen" when there were none

// live: result card at the end of the call, with a link to the stored call in the history
function showResult(result, callId, cost) {
  const card = buildResultCard(result, result ? `Ergebnis gespeichert: ${result.startup}` : "Kein Ergebnis");
  if (cost) card.appendChild(costLine(cost));
  if (callId) {
    const actions = document.createElement("div");
    actions.className = "actions";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "ghost";
    open.textContent = "Im Verlauf öffnen";
    open.addEventListener("click", () => { past.selected = callId; showView("history"); });
    actions.appendChild(open);
    card.appendChild(actions);
  }
  $("#transcript").appendChild(card);
  scrollDown();
}

function buildResultCard(result, title) {
  const card = document.createElement("section");
  card.className = "result";
  const h = document.createElement("h2");
  h.textContent = title;
  card.appendChild(h);
  if (!result) {
    const p = document.createElement("p");
    p.textContent = "Das Gespräch war zu kurz für eine Auswertung.";
    card.appendChild(p);
  } else {
    const chips = document.createElement("div");
    chips.className = "chips";
    for (const v of [result.sector, result.stage]) {
      const c = document.createElement("span");
      c.className = "chip";
      c.textContent = v;
      chips.appendChild(c);
    }
    const summary = document.createElement("p");
    summary.textContent = result.summary;
    const dl = document.createElement("dl");
    for (const [key, label] of RESULT_FIELDS) {
      if (key === "further_topics" && NO_VALUE.has((result[key] || "").trim())) continue;  // older calls / no own topics
      const dt = document.createElement("dt");
      dt.textContent = label;
      const dd = document.createElement("dd");
      dd.textContent = result[key];
      dl.append(dt, dd);
    }
    if (result.open_points && result.open_points.length) {
      const dt = document.createElement("dt");
      dt.textContent = "Offene Punkte";
      const dd = document.createElement("dd");
      const ul = document.createElement("ul");
      for (const p of result.open_points) {
        const li = document.createElement("li");
        li.textContent = p;
        ul.appendChild(li);
      }
      dd.appendChild(ul);
      dl.append(dt, dd);
    }
    card.append(chips, summary, dl);
  }
  return card;
}

// ---------- history of past calls ----------
// The server stores every call in SQLite; GET /api/calls lists them, GET /api/calls/<id> returns one.
const past = { selected: null };  // ("history" would clash with the browser's window.history)
const END_REASON = { completed: "abgeschlossen", stopped: "gestoppt", disconnected: "Verbindung getrennt" };
const fmtDay = new Intl.DateTimeFormat("de-CH", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" });
const fmtLongDay = new Intl.DateTimeFormat("de-CH", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const fmtTime = new Intl.DateTimeFormat("de-CH", { hour: "2-digit", minute: "2-digit" });
const fmtClock = new Intl.DateTimeFormat("de-CH", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

async function loadCallList() {
  const list = $("#call-list");
  let calls;
  try {
    calls = await api("/api/calls");
  } catch (err) {
    list.innerHTML = "";
    return detailMessage("Der Verlauf konnte nicht geladen werden (" + err.message + ").");
  }
  list.innerHTML = "";
  if (!calls.length) return detailMessage("Noch keine Gespräche gespeichert. Nach dem ersten Gespräch erscheint es hier.");
  for (const c of calls) {
    const li = document.createElement("li");
    li.innerHTML = `<button type="button" class="call-item"><span class="ci-top"><span class="ci-when"></span>` +
      `<span class="ci-dur"></span></span><span class="ci-name"></span><span class="ci-meta"></span></button>`;
    const start = new Date(c.started_at);
    li.querySelector(".ci-when").textContent = `${fmtDay.format(start)} · ${fmtTime.format(start)}`;
    li.querySelector(".ci-dur").textContent = duration(c.started_at, c.ended_at);
    li.querySelector(".ci-name").textContent = c.startup || "Ohne Namen";
    li.querySelector(".ci-meta").textContent =
      `${c.topics_clear}/${c.topics_total} Themen geklärt · ${END_REASON[c.end_reason] || c.end_reason}`;
    const button = li.querySelector("button");
    button.dataset.id = c.id;
    button.addEventListener("click", () => openCall(c.id));
    list.appendChild(li);
  }
  openCall(calls.some((c) => c.id === past.selected) ? past.selected : calls[0].id);  // newest by default
}

async function openCall(id) {
  past.selected = id;
  for (const b of document.querySelectorAll(".call-item")) b.setAttribute("aria-current", String(b.dataset.id === String(id)));
  let c;
  try {
    c = await api(`/api/calls/${id}`);
  } catch (err) {
    return detailMessage("Das Gespräch konnte nicht geladen werden (" + err.message + ").");
  }
  if (past.selected !== id) return;  // another call was clicked while this one was loading

  const name = c.startup || "Ohne Namen";
  const start = new Date(c.started_at);
  const head = document.createElement("header");
  head.className = "detail-head";
  head.innerHTML = `<div><h2></h2><div class="detail-meta"></div></div><button type="button" class="ghost danger">Löschen</button>`;
  head.querySelector("h2").textContent = name;
  head.querySelector(".detail-meta").textContent = `${fmtLongDay.format(start)} · ${fmtTime.format(start)}–` +
    `${fmtTime.format(new Date(c.ended_at))} Uhr · ${duration(c.started_at, c.ended_at)} · ${END_REASON[c.end_reason] || c.end_reason}`;
  head.querySelector("button").addEventListener("click", () => deleteCall(c.id, name, start));

  const sec = (x) => x.toFixed(1).replace(".", ",") + " s";
  const stats = document.createElement("div");
  stats.className = "chips";
  const facts = [`${c.transcript.filter((m) => m.role === "founder").length} Antworten des Gründers`,
                 `${c.topics_clear}/${c.topics_total} Themen geklärt`];
  if (c.avg_latency != null) facts.push(`Antwortzeit Ø ${sec(c.avg_latency)} · max ${sec(c.max_latency)}`);
  if (c.settings) facts.push(callSettingsText(c.settings));   // which settings this call ran with
  if (c.cost_usd != null) facts.push(`Kosten ≈ ${costText(c.cost_usd)}`);
  for (const text of facts) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.textContent = text;
    stats.appendChild(chip);
  }

  // transcript with the time of every message + the checklist as it was at the end of the call
  const body = document.createElement("div");
  body.className = "detail-body";
  const transcript = document.createElement("div");
  transcript.className = "past-transcript";
  transcript.innerHTML = `<div class="topics-head">Transkript</div>`;
  const agentName = (c.settings && c.settings.agent_name) || "Agent";
  for (const m of c.transcript) {
    const msg = addMessage(m.role === "agent" ? "agent" : "user", transcript, m.role === "agent" ? agentName : "Gründer");
    msg.querySelector(".bubble").textContent = m.text;
    msg.querySelector(".meta").textContent = fmtClock.format(new Date(m.at));
  }
  const topics = document.createElement("aside");
  topics.className = "topics";
  topics.innerHTML = `<div class="topics-head">Gesprächsstand am Ende</div><ol class="topic-list"></ol>`;
  renderTopics(c.interview.topics, topics.querySelector("ol"));
  body.append(transcript, topics);

  const detail = $("#call-detail");
  detail.replaceChildren(...[head, stats, buildResultCard(c.result, "Ergebnis"), buildLatencyChart(c.latencies), body]
    .filter(Boolean));
  if (c.usage && c.usage.cost_usd) stats.after(costLine(c.usage.cost_usd));
  detail.scrollTop = 0;
}

// response time of every answer (history only): one bar per answer, split into where the time went.
// Colours: validated categorical palette for the dark surface (dataviz validator: contrast, CVD, lightness).
const LAT_PARTS = [["endpointing", "Pause erkennen", "#3987e5"], ["llm", "Claude", "#199e70"],
                   ["tts", "Stimme", "#d95926"], ["held", "Warten auf Satzende", "#9085e9"]];
const LAT_LIMIT_S = 2;   // the requirement: answer within 1-2 s

function buildLatencyChart(latencies) {
  if (!latencies || !latencies.length) return null;
  const sec = (x) => x.toFixed(2).replace(".", ",") + " s";
  const parts = LAT_PARTS.filter(([key]) => latencies.some((l) => (l[key] || 0) > 0.05));
  const max = Math.max(3, ...latencies.map((l) => l.total || 0));
  const card = document.createElement("section");
  card.className = "lat-card";
  card.innerHTML = `<div class="lat-head"><h3>Antwortzeiten <span>letztes Wort → erster Ton</span></h3>` +
                   `<ul class="lat-legend"></ul></div><ol class="lat-rows"></ol>`;
  const legend = card.querySelector(".lat-legend");
  for (const [, label, color] of parts) {
    const li = document.createElement("li");
    li.innerHTML = `<i></i><span></span>`;
    li.querySelector("i").style.background = color;
    li.querySelector("span").textContent = label;
    legend.appendChild(li);
  }
  const limit = document.createElement("li");
  limit.innerHTML = `<i class="limit"></i><span>Grenze ${LAT_LIMIT_S} s</span>`;
  legend.appendChild(limit);

  const rows = card.querySelector(".lat-rows");
  rows.style.setProperty("--limit", `${(LAT_LIMIT_S / max) * 100}%`);
  latencies.forEach((l, i) => {
    const li = document.createElement("li");
    li.className = "lat-row";
    li.tabIndex = 0;   // keyboard users reach the tooltip text too
    const detail = parts.map(([key, label]) => `${label} ${sec(Math.max(0, l[key] || 0))}`).join(" · ");
    li.title = `Antwort ${i + 1}: ${sec(l.total || 0)} – ${detail}`;
    li.setAttribute("aria-label", li.title);
    li.innerHTML = `<span class="lat-n"></span><span class="lat-track"></span><span class="lat-v"></span>`;
    li.querySelector(".lat-n").textContent = i + 1;
    const track = li.querySelector(".lat-track");
    for (const [key, , color] of parts) {
      const v = Math.max(0, l[key] || 0);
      if (v < 0.005) continue;
      const seg = document.createElement("i");
      seg.style.width = `${(v / max) * 100}%`;
      seg.style.background = color;
      track.appendChild(seg);
    }
    li.querySelector(".lat-v").textContent = sec(l.total || 0);
    rows.appendChild(li);
  });
  return card;
}

async function deleteCall(id, name, start) {
  if (!confirm(`Gespräch „${name}“ vom ${fmtDay.format(start)}, ${fmtTime.format(start)} Uhr endgültig löschen?`)) return;
  try {
    await api(`/api/calls/${id}`, { method: "DELETE" });
  } catch (err) {
    alert("Löschen fehlgeschlagen (" + err.message + ").");
    return;
  }
  past.selected = null;
  loadCallList();
}

function detailMessage(text) {
  const p = document.createElement("p");
  p.className = "detail-message";
  p.textContent = text;
  $("#call-detail").replaceChildren(p);
}

function duration(from, to) {
  const s = Math.max(0, Math.round((new Date(to) - new Date(from)) / 1000));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

async function api(url, options) {
  const r = await fetch(url, options);
  if (!r.ok) {
    // FastAPI explains what was wrong: a text (404) or a list of checks that failed (422)
    let detail = "";
    try {
      const body = await r.json();
      detail = typeof body.detail === "string" ? body.detail : (body.detail || []).map((d) => d.msg).join("; ");
    } catch (_) { /* no JSON body */ }
    throw new Error(`Fehler ${r.status}${detail ? ": " + detail : ""}`);
  }
  return r.json();
}

// ---------- cost of a call (measured on the server: tokens, audio seconds, characters) ----------
const COST_PARTS = [["reply", "Antworten"], ["analyst", "Mitschreiben"], ["result", "Ergebnis"],
                    ["stt", "Spracherkennung"], ["tts", "Stimme"]];

function costText(usd) {
  return usd < 0.1 ? `${(usd * 100).toFixed(1).replace(".", ",")} US-Cent` : `${usd.toFixed(2).replace(".", ",")} USD`;
}

function costLine(cost) {
  const p = document.createElement("p");
  p.className = "hint cost";
  const parts = COST_PARTS.filter(([key]) => cost[key]).map(([key, label]) => `${label} ${costText(cost[key])}`);
  p.textContent = `Kosten dieses Gesprächs ≈ ${costText(cost.total)} (${parts.join(" · ")})`;
  return p;
}

// ---------- settings (saved on the server, apply from the next call on) ----------
const LANGUAGE_NAME = { de: "Deutsch", en: "English" };
const PATIENCE_NAME = { fast: "zügig", normal: "normal", patient: "geduldig" };
const PATIENCE_HINT = {
  fast: "Standard. Antwortet nach 0,25 s Pause; mitten im Satz spricht sie nach 1 s Stille. Am schnellsten – fällt aber eher ins Wort.",
  normal: "Antwortet nach 0,3 s Pause; mitten im Satz („… und ich bringe Erfahrung in“) spricht sie nach 1,5 s Stille.",
  patient: "Antwortet nach 0,6 s Pause; mitten im Satz spricht sie nach 2 s Stille. Für Gründer, die beim Sprechen " +
           "nachdenken – jede Antwort kommt dafür etwas später.",
};
const DEEPGRAM_NAME = { de: "Elara", en: "Thalia" };
const MAX_TOPICS = 10;

async function loadSettings() {
  try {
    const r = await api("/api/settings");
    setup.current = r.settings;
    setup.defaults = r.defaults;
  } catch (err) {
    showError("Einstellungen konnten nicht geladen werden (" + err.message + ").");
    return;
  }
  applySettingsToPage(setup.current);
}

function isDu(s) { return s.language === "de" && s.address === "du"; }
function founderLabel() { return setup.current && isDu(setup.current) ? "Du" : "Sie"; }

// topics a new call starts with: the active ones from the question catalogue
function startTopics() {
  if (!setup.current) return DEFAULT_TOPICS;
  return setup.current.topics.filter((t) => t.enabled)
    .map((t) => ({ title: t.title, status: "open", notes: "", asked: 0, closed: false }));
}

function listText(items) {
  return items.length <= 1 ? items.join("") : `${items.slice(0, -1).join(", ")} und ${items[items.length - 1]}`;
}

function settingsText(s) {
  const parts = [LANGUAGE_NAME[s.language]];
  if (s.language === "de") parts.push(s.address === "du" ? "Du" : "Sie");
  parts.push(`Stimme ${s.voice === "elevenlabs" ? "Bella" : DEEPGRAM_NAME[s.language]}`);
  parts.push(`Geduld ${PATIENCE_NAME[s.patience]}`);
  parts.push(`${s.topics.filter((t) => t.enabled).length} Themen`);
  return parts.join(" · ");
}

// for the history: settings as stored with a call (older calls lack some fields -> the defaults back then)
function callSettingsText(cs) {
  const lang = cs.language || "de";
  const parts = [cs.agent_name || "Mila", LANGUAGE_NAME[lang] || lang];
  if (lang === "de") parts.push(cs.address === "du" ? "Du" : "Sie");
  parts.push(`Geduld ${PATIENCE_NAME[cs.patience] || "normal"}`);
  return parts.join(" · ");
}

// the live page reflects the settings: name, Du/Sie texts, the topics the agent will ask about
function applySettingsToPage(s) {
  const du = isDu(s);
  $("#agent-name").textContent = s.agent_name;
  if ($("#empty")) {   // start screen (gone once a call has started)
    $("#empty-title").textContent = du ? "Erzähl von deinem Startup" : "Erzählen Sie von Ihrem Startup";
    $("#empty-intro").textContent = `${s.agent_name} stellt Fragen zu ` +
      `${listText(s.topics.filter((t) => t.enabled).map((t) => t.title))} und hakt nach, wenn etwas offen bleibt.`;
    $("#empty-hint").textContent = du
      ? "Klick auf „Gespräch starten“ und erlaube den Mikrofonzugriff. Am besten mit Kopfhörern sprechen."
      : "Klicken Sie auf „Gespräch starten“ und erlauben Sie den Mikrofonzugriff. Am besten mit Kopfhörern sprechen.";
    $("#setup-summary").textContent = settingsText(s);
    renderTopics(startTopics());
  }
}

function fillSettingsForm(s) {
  const f = $("#settings-form");
  f.elements.agent_name.value = s.agent_name;
  for (const name of ["language", "address", "voice", "patience"]) {
    for (const r of f.querySelectorAll(`input[name="${name}"]`)) r.checked = r.value === s[name];
  }
  $("#topic-editor").replaceChildren(...s.topics.map(topicRow));
  updateFormHints();
  formMessage("");
}

function radioValue(name) {
  const r = $(`#settings-form input[name="${name}"]:checked`);
  return r ? r.value : null;
}

// hints that depend on the current choice
function updateFormHints() {
  const english = radioValue("language") === "en";
  for (const r of document.querySelectorAll('#settings-form input[name="address"]')) r.disabled = english;
  $("#address-hint").textContent = english ? "Auf Englisch gibt es kein Du/Sie." : "Wie die Agentin den Gründer anspricht.";
  $("#deepgram-voice-name").textContent = DEEPGRAM_NAME[english ? "en" : "de"];
  $("#patience-hint").textContent = PATIENCE_HINT[radioValue("patience")] || "";
  $("#topic-add").disabled = document.querySelectorAll("#topic-editor .topic-row").length >= MAX_TOPICS;
}

// one editable topic: on/off, title, goal; own topics can be removed (standard ones only switched off)
function topicRow(t) {
  const standard = setup.defaults && setup.defaults.topics.some((d) => d.id === t.id);
  const li = document.createElement("li");
  li.className = "topic-row";
  li.dataset.id = t.id;
  li.innerHTML = `<input type="checkbox" class="t-on"><div class="tf"><input class="t-title" maxlength="40" ` +
    `placeholder="Titel, z. B. Geschäftsmodell"><textarea class="t-goal" rows="2" maxlength="240" ` +
    `placeholder="Was die Agentin wissen muss (optional)"></textarea></div>`;
  const on = li.querySelector(".t-on");
  on.checked = t.enabled;
  li.toggleAttribute("data-off", !t.enabled);
  on.addEventListener("change", () => li.toggleAttribute("data-off", !on.checked));
  li.querySelector(".t-title").value = t.title;
  li.querySelector(".t-goal").value = t.goal;
  on.setAttribute("aria-label", `Thema „${t.title || "neu"}“ abfragen`);
  li.querySelector(".t-title").setAttribute("aria-label", "Titel des Themas");
  li.querySelector(".t-goal").setAttribute("aria-label", "Ziel des Themas");
  if (!standard) {
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "ghost remove";
    remove.textContent = "Entfernen";
    remove.addEventListener("click", () => { li.remove(); updateFormHints(); });
    li.appendChild(remove);
  }
  return li;
}

function readSettingsForm() {
  return {
    agent_name: $("#set-name").value.trim(),
    language: radioValue("language"),
    address: radioValue("address"),
    voice: radioValue("voice"),
    patience: radioValue("patience"),
    topics: [...document.querySelectorAll("#topic-editor .topic-row")].map((li) => ({
      id: li.dataset.id,
      title: li.querySelector(".t-title").value.trim(),
      goal: li.querySelector(".t-goal").value.trim(),
      enabled: li.querySelector(".t-on").checked,
    })),
  };
}

// the same checks the server makes - but with a clear message and the cursor in the right field
function checkSettings(s) {
  if (!s.agent_name) return ["Bitte einen Namen für die Agentin eingeben.", $("#set-name")];
  const rows = [...document.querySelectorAll("#topic-editor .topic-row")];
  const noTitle = s.topics.findIndex((t) => !t.title);
  if (noTitle >= 0) return ["Jedes Thema braucht einen Titel.", rows[noTitle].querySelector(".t-title")];
  if (!s.topics.some((t) => t.enabled)) return ["Mindestens ein Thema muss aktiv sein.", rows[0].querySelector(".t-on")];
  return null;
}

function formMessage(text, kind = "") {
  const el = $("#settings-msg");
  el.textContent = text;
  el.dataset.kind = kind;
}

$("#settings-form").addEventListener("change", updateFormHints);
$("#settings-cancel").addEventListener("click", () => showView("call"));
$("#settings-reset").addEventListener("click", () => {
  fillSettingsForm(setup.defaults);
  formMessage("Standard geladen – zum Übernehmen „Speichern“ klicken.");
});
$("#topic-add").addEventListener("click", () => {
  const li = topicRow({ id: "custom-" + Date.now().toString(36), title: "", goal: "", enabled: true });
  $("#topic-editor").appendChild(li);
  updateFormHints();
  li.querySelector(".t-title").focus();
});
$("#settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const s = readSettingsForm();
  const problem = checkSettings(s);
  if (problem) {
    formMessage(problem[0], "error");
    problem[1].focus();
    return;
  }
  try {
    const r = await api("/api/settings", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(s),
    });
    setup.current = r.settings;
  } catch (err) {
    formMessage("Speichern fehlgeschlagen (" + err.message + ").", "error");
    return;
  }
  applySettingsToPage(setup.current);
  showView("call");
});

// ---------- small UI helpers ----------
function setStatus(state) {
  const el = $("#status");
  el.dataset.state = state;
  document.body.dataset.state = state;   // the dock's wave follows it (speaking = moving bars)
  const orb = { listening: "listening", thinking: "thinking", saving: "thinking", speaking: "talking" }[state] ?? null;
  window.dispatchEvent(new CustomEvent("orb-state", { detail: orb }));   // Mila's orb (D47)
  $("#status-text").textContent = STATUS_TEXT[state] || state;
}

function setButton(mode, label) {
  $("#call").dataset.mode = mode;
  $("#call").disabled = mode === "busy";
  $("#call-label").textContent = label;
  // no history or settings while a call runs: the live view must stay visible, settings apply to the next call
  for (const id of ["#history-btn", "#settings-btn", "#setup-change"]) {
    const el = $(id);   // "#setup-change" sits on the start screen, which is gone once a call has started
    if (el) el.disabled = mode !== "start";
  }
}

function showError(text) {
  const el = $("#error");
  el.textContent = text;
  el.hidden = false;
}

function hideError() { $("#error").hidden = true; }
