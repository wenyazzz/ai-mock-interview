/* Configurable Int16 mono, 40 ms frames. The active attempt owns each frame. */
class PcmRecorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = []; this.frame = []; this.position = 0; this.active = false; this.targetRate = 16000;
    this.port.onmessage = event => {
      if (event.data.type === "active") { this.active = event.data.value; this.targetRate = event.data.sampleRate === 24000 ? 24000 : 16000; this.samples = []; this.frame = []; this.position = 0; }
    };
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel || !this.active) return true;
    let energy = 0;
    for (const value of channel) energy += value * value;
    this.port.postMessage({ type: "level", rms: Math.sqrt(energy / channel.length) });
    this.samples.push(...channel);
    const ratio = sampleRate / this.targetRate;
    while (this.position + ratio <= this.samples.length) {
      const lo = Math.floor(this.position), hi = Math.floor(this.position + ratio);
      let sum = 0;
      for (let index = lo; index < hi; index++) sum += this.samples[index];
      const value = Math.max(-1, Math.min(1, sum / (hi - lo)));
      this.frame.push(Math.round(value * (value < 0 ? 32768 : 32767)));
      this.position += ratio;
      if (this.frame.length === this.targetRate * 0.04) {
        const pcm = new Int16Array(this.frame);
        this.port.postMessage({ type: "pcm", buffer: pcm.buffer }, [pcm.buffer]); this.frame = [];
      }
    }
    const consumed = Math.floor(this.position);
    this.samples = this.samples.slice(consumed); this.position -= consumed;
    return true;
  }
}
registerProcessor("pcm-recorder", PcmRecorder);
