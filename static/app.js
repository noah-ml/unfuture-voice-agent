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
    case "result": renderTopics(ev.topics); showResult(ev.result); break;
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

function addMessage(role) {
  const msg = document.createElement("div");
  msg.className = `msg ${role}`;
  msg.innerHTML = `<div class="who"></div><div class="bubble"></div><div class="meta"></div>`;
  msg.querySelector(".who").textContent = role === "agent" ? $("#agent-name").textContent : "Sie";
  $("#transcript").appendChild(msg);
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
function renderTopics(topics) {
  const list = $("#topic-list");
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

function showResult(result) {
  const card = document.createElement("section");
  card.className = "result";
  const h = document.createElement("h2");
  card.appendChild(h);
  if (!result) {
    h.textContent = "Kein Ergebnis";
    const p = document.createElement("p");
    p.textContent = "Das Gespräch war zu kurz für eine Auswertung.";
    card.appendChild(p);
  } else {
    h.textContent = `Ergebnis gespeichert: ${result.startup}`;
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
  $("#transcript").appendChild(card);
  scrollDown();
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
}

function showError(text) {
  const el = $("#error");
  el.textContent = text;
  el.hidden = false;
}

function hideError() { $("#error").hidden = true; }
