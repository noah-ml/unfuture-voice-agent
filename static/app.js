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
};

renderTopics(DEFAULT_TOPICS);
$("#call").addEventListener("click", () => (call.running ? stopCall() : startCall()));
$("#history-btn").addEventListener("click", () => showHistory(!past.open));

// ---------- start / stop ----------
async function startCall() {
  setButton("busy", "Verbinde …");
  setStatus("connecting");
  hideError();
  try {
    call.ctx = new AudioContext();  // must be created inside a click (browser autoplay rules)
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

  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.binaryType = "arraybuffer";
  call.ws = ws;
  ws.onopen = () => {
    ws.send(JSON.stringify({ type: "start" }));
    call.running = true;
    clearTranscript();
    renderTopics(DEFAULT_TOPICS);
    setButton("stop", "Gespräch beenden");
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
  if (call.ctx) call.ctx.close();
  Object.assign(call, { ctx: null, stream: null, mic: null, agentMsg: null, userMsg: null, agentTurn: -1 });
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
    case "latency": showLatency(ev); break;
    case "state": renderTopics(ev.topics); break;
    case "result": renderTopics(ev.topics); showResult(ev.result, ev.call_id); break;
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
  node.connect(ctx.destination);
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
  $("#latency").hidden = true;
}

// one speech bubble; used live (#transcript) and for past calls (history view)
function addMessage(role, container = $("#transcript"), who = role === "agent" ? $("#agent-name").textContent : "Sie") {
  const msg = document.createElement("div");
  msg.className = `msg ${role}`;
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
    call.agentMsg = addMessage("agent");
    call.agentTurn = turn;
  }
  const bubble = call.agentMsg.querySelector(".bubble");
  bubble.textContent = (bubble.textContent + " " + sentence).trim();
  scrollDown();
}

function showLatency(ev) {
  const s = (x) => x.toFixed(2).replace(".", ",") + " s";
  const parts = `Pause ${s(ev.endpointing)} · Claude ${s(ev.llm)} · Stimme ${s(ev.tts)}`;
  $("#latency").hidden = false;
  $("#lat-total").textContent = s(ev.total);
  $("#lat-parts").textContent = `(${parts})`;
  if (call.agentMsg) call.agentMsg.querySelector(".meta").textContent = `Antwort nach ${s(ev.total)}`;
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
}

// ---------- result card ----------
const RESULT_FIELDS = [
  ["team", "Team"], ["product", "Produkt"], ["traction", "Traktion"], ["market", "Markt & Wettbewerb"],
  ["funding_need", "Finanzierungsbedarf"], ["round", "Runde"], ["next_step", "Nächster Schritt"],
];

// live: result card at the end of the call, with a link to the stored call in the history
function showResult(result, callId) {
  const card = buildResultCard(result, result ? `Ergebnis gespeichert: ${result.startup}` : "Kein Ergebnis");
  if (callId) {
    const actions = document.createElement("div");
    actions.className = "actions";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "ghost";
    open.textContent = "Im Verlauf öffnen";
    open.addEventListener("click", () => { past.selected = callId; showHistory(true); });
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
const past = { open: false, selected: null };  // ("history" would clash with the browser's window.history)
const END_REASON = { completed: "abgeschlossen", stopped: "gestoppt", disconnected: "Verbindung getrennt" };
const fmtDay = new Intl.DateTimeFormat("de-CH", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" });
const fmtLongDay = new Intl.DateTimeFormat("de-CH", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const fmtTime = new Intl.DateTimeFormat("de-CH", { hour: "2-digit", minute: "2-digit" });
const fmtClock = new Intl.DateTimeFormat("de-CH", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

function showHistory(open) {
  past.open = open;
  $("#history").hidden = !open;
  $(".stage").hidden = open;
  $(".bottom").hidden = open;
  $("#history-btn").setAttribute("aria-pressed", String(open));
  $("#history-label").textContent = open ? "Zum Gespräch" : "Verlauf";
  if (open) loadCallList();
}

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
  detail.replaceChildren(head, stats, buildResultCard(c.result, "Ergebnis"), body);
  detail.scrollTop = 0;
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
  if (!r.ok) throw new Error(`Fehler ${r.status}`);
  return r.json();
}

// ---------- small UI helpers ----------
function setStatus(state) {
  const el = $("#status");
  el.dataset.state = state;
  $("#status-text").textContent = STATUS_TEXT[state] || state;
}

function setButton(mode, label) {
  $("#call").dataset.mode = mode;
  $("#call").disabled = mode === "busy";
  $("#call-label").textContent = label;
  $("#history-btn").disabled = mode !== "start";  // no history while a call runs: the live view must stay visible
}

function showError(text) {
  const el = $("#error");
  el.textContent = text;
  el.hidden = false;
}

function hideError() { $("#error").hidden = true; }
