export class SilenceDetector {
  private hasSpoken = false;
  private quietSince: number | null = null;
  constructor(
    private silenceMs = 3000,
    private threshold = 0.02,
  ) {}
  reset(): void {
    this.hasSpoken = false;
    this.quietSince = null;
  }
  update(
    rms: number,
    now: number,
  ): { shouldSubmit: boolean; remainingMs: number; hasSpoken: boolean } {
    if (rms >= this.threshold) {
      this.hasSpoken = true;
      this.quietSince = null;
    } else if (this.hasSpoken && this.quietSince === null)
      this.quietSince = now;
    const quietMs = this.quietSince === null ? 0 : now - this.quietSince;
    return {
      shouldSubmit: this.hasSpoken && quietMs >= this.silenceMs,
      remainingMs: Math.max(0, this.silenceMs - quietMs),
      hasSpoken: this.hasSpoken,
    };
  }
}

/** Conservative local guard; it does not claim semantic completeness from silence alone. */
export function readyToFinish(
  text: string,
  stable: boolean,
  unchangedMs: number,
  conservative = true,
): boolean {
  if (!conservative) return true;
  const trimmed = text.trim().replace(/[，,、:：\s]+$/, "");
  if (!trimmed || !stable || unchangedMs < 1600) return false;
  if (
    /^(让我|我再|我先)?(想一下|想一想|思考一下|等一下)[。.!！]?$/.test(trimmed)
  )
    return false;
  return !/(因为|所以|但是|然后|如果|比如|例如|首先|其次|还有|以及|也就是|我的意思是|一种是|分别是|包括|和|或者|because|however|and|or|such as)[。.!！]?$/i.test(
    trimmed,
  );
}

export function resampleToPCM(
  input: Float32Array,
  sourceRate: number,
  targetRate = 16000,
): Int16Array {
  const ratio = sourceRate / targetRate;
  const length = Math.floor(input.length / ratio);
  const output = new Int16Array(length);
  for (let i = 0; i < length; i++) {
    const start = Math.floor(i * ratio),
      end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let total = 0;
    for (let j = start; j < end; j++) total += input[j];
    const value = Math.max(-1, Math.min(1, total / Math.max(1, end - start)));
    output[i] = Math.round(value * (value < 0 ? 32768 : 32767));
  }
  return output;
}

export class AudioFramer {
  private pending = new Int16Array(0);
  get pendingSamples(): number {
    return this.pending.length;
  }
  push(input: Int16Array): Int16Array[] {
    const merged = new Int16Array(this.pending.length + input.length);
    merged.set(this.pending);
    merged.set(input, this.pending.length);
    const frames: Int16Array[] = [];
    let cursor = 0;
    while (cursor + 640 <= merged.length) {
      frames.push(merged.slice(cursor, cursor + 640));
      cursor += 640;
    }
    this.pending = merged.slice(cursor);
    return frames;
  }
}
