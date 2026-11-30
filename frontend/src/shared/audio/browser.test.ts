// @vitest-environment jsdom
import {
  BrowserRecognition,
  type RecognitionEvent,
} from "@/shared/audio/browser";
import { afterEach, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("浏览器识别重启后保留已确定文本，停止时不把临时字幕当作最终证据", async () => {
  vi.useFakeTimers();
  const recognizer = {
    lang: "",
    continuous: false,
    interimResults: false,
    start: vi.fn(),
    stop: vi.fn(),
    abort: vi.fn(),
    onresult: null as ((event: RecognitionEvent) => void) | null,
    onend: null as (() => void) | null,
    onerror: null,
  };
  vi.stubGlobal("SpeechRecognition", function () {
    return recognizer;
  });
  const changes = vi.fn();
  const recognition = new BrowserRecognition();
  recognition.start(changes, vi.fn());
  const result = (text: string, final: boolean) =>
    recognizer.onresult?.({
      results: [
        { 0: { transcript: text, confidence: 0 }, length: 1, isFinal: final },
      ],
      resultIndex: 0,
    } as unknown as RecognitionEvent);
  result("我负责接口。", true);
  recognizer.onend?.();
  result("使用缓存", false);
  expect(recognition.draftText).toBe("我负责接口。使用缓存");
  const stopping = recognition.stop();
  await vi.advanceTimersByTimeAsync(250);
  expect(await stopping).toBe("我负责接口。");
  expect(changes).toHaveBeenLastCalledWith("我负责接口。使用缓存", false);
});
