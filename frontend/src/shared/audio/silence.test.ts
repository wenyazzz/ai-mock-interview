import {
  AudioFramer,
  SilenceDetector,
  readyToFinish,
  resampleToPCM,
} from "@/shared/audio/silence";
import { describe, expect, it } from "vitest";

describe("语音作答静音与分帧", () => {
  it("临时字幕、思考口令和未完句继续等待，简短完整回答可以结束", () => {
    expect(readyToFinish("因为", true, 5000)).toBe(false);
    expect(readyToFinish("让我想一下", true, 5000)).toBe(false);
    expect(readyToFinish("使用唯一约束防止重复", false, 5000)).toBe(false);
    expect(readyToFinish("使用唯一约束防止重复", true, 400)).toBe(false);
    expect(readyToFinish("使用唯一约束防止重复。", true, 3000)).toBe(true);
  });
  it("尚未开口时不会把思考时间自动提交", () => {
    const detector = new SilenceDetector(3000, 0.02);
    expect(detector.update(0, 0).shouldSubmit).toBe(false);
    expect(detector.update(0, 9000).shouldSubmit).toBe(false);
  });
  it("开口后连续静音 3 秒才提交，继续说话会重置静音", () => {
    const detector = new SilenceDetector(3000, 0.02);
    detector.update(0.1, 0);
    detector.update(0, 100);
    expect(detector.update(0, 2500).shouldSubmit).toBe(false);
    detector.update(0.1, 2600);
    detector.update(0, 2700);
    expect(detector.update(0, 5700).shouldSubmit).toBe(true);
  });
  it("48 kHz 信号重采样为 16 kHz 并在信号边界限制 PCM 幅度", () => {
    const input = Float32Array.from({ length: 1920 }, () => 2);
    const output = resampleToPCM(input, 48000);
    expect(output.length).toBe(640);
    expect(output.every((sample) => sample === 32767)).toBe(true);
  });
  it("输入块任意切分仍产生完整 40 ms 音频帧", () => {
    const framer = new AudioFramer();
    expect(framer.push(new Int16Array(300))).toHaveLength(0);
    const frames = framer.push(new Int16Array(1000));
    expect(frames).toHaveLength(2);
    expect(frames.every((frame) => frame.byteLength === 1280)).toBe(true);
    expect(framer.pendingSamples).toBe(20);
  });
});
