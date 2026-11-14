// Runs in the browser's audio thread. Converts microphone audio (usually 48 kHz, float numbers)
// into what Deepgram expects: 16 kHz, 16-bit integers, sent in 50 ms pieces.
class MicProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;     // e.g. 48000 / 16000 = 3 input samples per output sample
    this.carry = new Float32Array(0);    // input samples not used yet
    this.frac = 0;                       // fractional read position (for 44.1 kHz devices)
    this.chunk = new Int16Array(800);    // 800 samples = 50 ms at 16 kHz
    this.filled = 0;
  }

  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input) return true;
    const data = new Float32Array(this.carry.length + input.length);
    data.set(this.carry);
    data.set(input, this.carry.length);

    let pos = this.frac;
    while (pos + this.ratio <= data.length) {
      // average the input samples that fall into one output sample (simple low-pass + downsample)
      const start = Math.floor(pos);
      const end = Math.max(start + 1, Math.floor(pos + this.ratio));
      let sum = 0;
      for (let i = start; i < end; i++) sum += data[i];
      const v = Math.max(-1, Math.min(1, sum / (end - start)));
      this.chunk[this.filled++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      if (this.filled === this.chunk.length) {
        this.port.postMessage(this.chunk.buffer, [this.chunk.buffer]);
        this.chunk = new Int16Array(800);
        this.filled = 0;
      }
      pos += this.ratio;
    }
    const used = Math.floor(pos);
    this.carry = data.slice(used);
    this.frac = pos - used;
    return true;
  }
}

registerProcessor("mic-processor", MicProcessor);
