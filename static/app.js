// Browser side of the call: microphone -> server, server audio -> speakers, events -> transcript.
const $ = (sel) => document.querySelector(sel);

const STATUS_TEXT = {
  idle: "Bereit", connecting: "Verbinde …", listening: "Hört zu", thinking: "Denkt nach",
  speaking: "Spricht", ended: "Beendet",
};
const TTS_SAMPLE_RATE = 24000;

const call = {
  ws: null, ctx: null, stream: null, mic: null, running: false,
  nextTime: 0, sources: new Set(),       // audio playback queue
  agentMsg: null, agentTurn: -1, userMsg: null,
};

$("#call").addEventListener("click", () => (call.running ? stopCall() : startCall()));

// ---------- start / stop ----------
async function startCall() {
  setButton("busy", "Verbinde …");
  setStatus("connecting");
  hideError();
  try {
    call.ctx = new AudioContext();  // must be created inside a click (browser autoplay rules)
    await call.ctx.audioWorklet.addModule("/static/mic-worklet.js");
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
    setButton("stop", "Gespräch beenden");
  };
  call.mic.port.onmessage = (e) => {
    if (call.running && ws.readyState === WebSocket.OPEN) ws.send(e.data);
  };
  ws.onmessage = (e) => (typeof e.data === "string" ? onEvent(JSON.parse(e.data)) : playAudio(e.data));
  ws.onerror = () => showError("Verbindung zum Server fehlgeschlagen. Läuft der Server?");
  ws.onclose = () => {
    if (call.running) { cleanup(); setStatus("ended"); }
  };
}

function stopCall() {
  if (call.ws && call.ws.readyState === WebSocket.OPEN) call.ws.send(JSON.stringify({ type: "stop" }));
  cleanup();
  setStatus("ended");
}

function cleanup() {
  call.running = false;
  stopPlayback();
  if (call.stream) call.stream.getTracks().forEach((t) => t.stop());
  if (call.mic) call.mic.port.onmessage = null;
  if (call.ws && call.ws.readyState <= WebSocket.OPEN) call.ws.close();
  if (call.ctx) call.ctx.close();
  Object.assign(call, { ws: null, ctx: null, stream: null, mic: null, agentMsg: null, userMsg: null, agentTurn: -1 });
  setButton("start", "Gespräch starten");
}

// ---------- server events ----------
function onEvent(ev) {
  switch (ev.type) {
    case "status": setStatus(ev.state); break;
    case "user_interim": showUser(ev.text, true); break;
    case "user_final": showUser(ev.text, false); call.agentMsg = null; break;
    case "agent": showAgent(ev.text, ev.turn); break;
    case "latency": showLatency(ev); break;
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
