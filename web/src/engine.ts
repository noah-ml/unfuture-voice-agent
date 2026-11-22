// The call without any UI (ported 1:1 from the old app.js, D48): microphone -> server, server audio -> speakers,
// server events -> callback. React only renders what this reports.
export type ServerEvent = { type: string; [key: string]: any }
export type Levels = { input: number; output: number }   // founder's mic / Mila's voice, 0..1

const TTS_SAMPLE_RATE = 24000

function makeAnalyser(ctx: AudioContext) {
  const a = ctx.createAnalyser()
  a.fftSize = 256                // 128 bands of ~190 Hz; a voice lives in the first ~20
  a.smoothingTimeConstant = 0.8  // calm movement instead of flicker
  a.minDecibels = -90
  a.maxDecibels = -20
  return a
}

function voiceLevel(bins: Uint8Array) {   // average loudness of the voice range, 0..1
  let sum = 0
  for (let i = 1; i <= 24; i++) sum += bins[i]
  return Math.min(1, sum / 24 / 120)
}

export class CallEngine {
  running = false
  private ws: WebSocket | null = null
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private mic: AudioWorkletNode | null = null
  private outAnalyser: AnalyserNode | null = null
  private inAnalyser: AnalyserNode | null = null
  private nextTime = 0
  private sources = new Set<AudioBufferSourceNode>()
  private stopTimer = 0
  private bins = { out: new Uint8Array(128), mic: new Uint8Array(128) }

  constructor(private version: string, private onEvent: (ev: ServerEvent) => void,
              private onClosed: () => void) {}

  /** Must be called inside a click (browser autoplay rules). Throws if the microphone is not allowed. */
  async start() {
    this.ctx = new AudioContext()
    this.outAnalyser = makeAnalyser(this.ctx)   // Mila's voice passes through it on the way to the speakers
    this.outAnalyser.connect(this.ctx.destination)
    try {
      await this.ctx.audioWorklet.addModule(`/static/mic-worklet.js?v=${this.version}`)
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      })
    } catch (err) {
      this.cleanup()
      throw err
    }
    // microphone -> worklet (16 kHz pieces) -> muted output (the graph must end somewhere to keep running)
    const source = this.ctx.createMediaStreamSource(this.stream)
    this.mic = new AudioWorkletNode(this.ctx, "mic-processor")
    const mute = this.ctx.createGain()
    mute.gain.value = 0
    source.connect(this.mic).connect(mute).connect(this.ctx.destination)
    this.inAnalyser = makeAnalyser(this.ctx)
    source.connect(this.inAnalyser).connect(mute)

    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`)
    ws.binaryType = "arraybuffer"
    this.ws = ws
    ws.onopen = () => {
      ws.send(JSON.stringify({ type: "start" }))
      this.running = true
      this.onEvent({ type: "_open" })
    }
    this.mic.port.onmessage = (e) => {
      if (this.running && ws.readyState === WebSocket.OPEN) ws.send(e.data)
    }
    ws.onmessage = (e) => (typeof e.data === "string" ? this.handle(JSON.parse(e.data)) : this.play(e.data))
    ws.onerror = () => this.onEvent({ type: "error", text: "Verbindung zum Server fehlgeschlagen. Läuft der Server?" })
    ws.onclose = () => { if (this.ws) this.cleanup() }
  }

  /** Stop listening and speaking at once; the connection stays open until the server sent the result. */
  stop() {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return this.cleanup()
    this.ws.send(JSON.stringify({ type: "stop" }))
    this.running = false
    this.stopMic()
    this.stopPlayback()
    this.stopTimer = window.setTimeout(() => this.cleanup(), 35000)
  }

  levels(): Levels {
    if (!this.outAnalyser || !this.inAnalyser) return { input: 0, output: 0 }
    this.outAnalyser.getByteFrequencyData(this.bins.out)
    this.inAnalyser.getByteFrequencyData(this.bins.mic)
    const output = voiceLevel(this.bins.out)
    return { input: output > 0.03 ? 0 : voiceLevel(this.bins.mic), output }
  }

  private handle(ev: ServerEvent) {
    if (ev.type === "hello" && ev.version !== this.version) {
      // an old tab talking to a newer server would show old behaviour: reload instead
      this.onEvent({ type: "error", text: "Es gibt eine neue Version – die Seite wird neu geladen …" })
      this.cleanup()
      setTimeout(() => location.reload(), 1000)
      return
    }
    if (ev.type === "interrupt") this.stopPlayback()
    this.onEvent(ev)
    if (ev.type === "ended") this.cleanup()
  }

  private play(buffer: ArrayBuffer) {
    const ctx = this.ctx
    if (!ctx || buffer.byteLength < 2) return
    const pcm = new Int16Array(buffer)
    const audio = ctx.createBuffer(1, pcm.length, TTS_SAMPLE_RATE)   // browser resamples to the device rate
    const channel = audio.getChannelData(0)
    for (let i = 0; i < pcm.length; i++) channel[i] = pcm[i] / 32768
    const node = ctx.createBufferSource()
    node.buffer = audio
    node.connect(this.outAnalyser || ctx.destination)
    // queue the pieces back to back; after a pause start 30 ms ahead to absorb network jitter
    if (this.nextTime < ctx.currentTime + 0.01) this.nextTime = ctx.currentTime + 0.03
    node.start(this.nextTime)
    this.nextTime += audio.duration
    this.sources.add(node)
    node.onended = () => {
      this.sources.delete(node)
      if (this.sources.size === 0) this.send({ type: "playback_idle" })
    }
  }

  private stopPlayback() {
    for (const node of this.sources) {
      node.onended = null
      try { node.stop() } catch { /* already stopped */ }
    }
    this.sources.clear()
    this.nextTime = 0
  }

  private send(event: object) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(event))
  }

  private stopMic() {
    this.stream?.getTracks().forEach((t) => t.stop())
    if (this.mic) this.mic.port.onmessage = null
  }

  private cleanup() {
    const wasActive = this.ws !== null || this.ctx !== null
    this.running = false
    clearTimeout(this.stopTimer)
    this.stopPlayback()
    this.stopMic()
    const ws = this.ws
    this.ws = null
    if (ws && ws.readyState <= WebSocket.OPEN) ws.close()
    this.ctx?.close()
    Object.assign(this, { ctx: null, stream: null, mic: null, outAnalyser: null, inAnalyser: null })
    if (wasActive) this.onClosed()
  }
}
