import { startSpeechPlayback } from "@/modules/model_config/api";
import type { SpeechSettings } from "@/modules/model_config/types";
import { speakText, speechCapabilities } from "@/shared/audio/browser";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/shared/audio/browser", () => ({
  speakText: vi.fn(() => vi.fn()),
  speechCapabilities: vi.fn(() => ({ synthesis: true })),
}));

const settings = {
  asr: "browser",
  tts: "openai",
  asr_config_id: null,
  tts_config_id: null,
  asr_model: "whisper-1",
  tts_model: "local-natural-speech",
  tts_voice: "zh-female",
  tts_base_url: "http://localhost:5000/v1",
  browser_voice: "default",
  tts_speed: 0.95,
} as SpeechSettings;

class TestAudio {
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  pause = vi.fn();
  play = vi.fn(async () => {});
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("试听使用已选择的语音服务", () => {
  it("把独立地址、音频模型和音色交给服务端，不使用浏览器声音", async () => {
    const audio = new TestAudio();
    const fetcher = vi.fn(async () => new Response(new Blob(["audio"])));
    vi.stubGlobal("fetch", fetcher);
    vi.stubGlobal(
      "Audio",
      vi.fn(function () {
        return audio;
      }),
    );
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:preview");
    const revoke = vi.spyOn(URL, "revokeObjectURL");
    const done = vi.fn();
    const controller = new AbortController();

    await startSpeechPlayback(
      "你好，我们开始面试。",
      settings,
      controller.signal,
      done,
    );
    const [url, init] = fetcher.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toBe("/api/v1/speech/synthesize");
    expect(JSON.parse(init.body as string)).toMatchObject({
      base_url: "http://localhost:5000/v1",
      model: "local-natural-speech",
      voice: "zh-female",
      speed: 0.95,
    });
    expect(speakText).not.toHaveBeenCalled();
    expect(audio.play).toHaveBeenCalledOnce();
    audio.onended?.();
    expect(done).toHaveBeenCalledOnce();
    expect(revoke).toHaveBeenCalledExactlyOnceWith("blob:preview");
  });

  it("停止试听后丢弃迟到的合成音频", async () => {
    let resolve!: (value: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((r) => {
            resolve = r;
          }),
      ),
    );
    const constructAudio = vi.fn();
    vi.stubGlobal("Audio", constructAudio);
    const create = vi.spyOn(URL, "createObjectURL");
    const controller = new AbortController();
    const pending = startSpeechPlayback(
      "迟到的问题",
      settings,
      controller.signal,
      vi.fn(),
    );
    controller.abort();
    resolve(new Response(new Blob(["late audio"])));

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(constructAudio).not.toHaveBeenCalled();
    expect(create).not.toHaveBeenCalled();
  });

  it("问题已替换时，迟到音频不能开始播放", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(new Blob(["obsolete question"]))),
    );
    const constructAudio = vi.fn();
    vi.stubGlobal("Audio", constructAudio);
    await expect(
      startSpeechPlayback(
        "旧问题",
        settings,
        new AbortController().signal,
        vi.fn(),
        undefined,
        () => false,
      ),
    ).rejects.toMatchObject({ name: "AbortError" });
    expect(constructAudio).not.toHaveBeenCalled();
  });

  it("取消正在播放的试听时释放音频资源", async () => {
    const audio = new TestAudio();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(new Blob(["audio"]))),
    );
    vi.stubGlobal(
      "Audio",
      vi.fn(function () {
        return audio;
      }),
    );
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:cancelled");
    const revoke = vi.spyOn(URL, "revokeObjectURL");
    const controller = new AbortController();
    const done = vi.fn();
    await startSpeechPlayback(
      "可以停止这段声音",
      settings,
      controller.signal,
      done,
    );

    controller.abort();
    expect(audio.pause).toHaveBeenCalledOnce();
    expect(revoke).toHaveBeenCalledExactlyOnceWith("blob:cancelled");
    expect(done).toHaveBeenCalledOnce();
    audio.onended?.();
    expect(done).toHaveBeenCalledOnce();
  });

  it("浏览器模式使用选定的系统音色", async () => {
    await startSpeechPlayback(
      "选定音色",
      { ...settings, tts: "browser", browser_voice: "zh-natural-system-voice" },
      new AbortController().signal,
      vi.fn(),
    );
    expect(speakText).toHaveBeenCalledWith(
      "选定音色",
      expect.any(Function),
      "zh-natural-system-voice",
    );
  });

  it("神经语音模式使用独立音色，不发送旧聊天地址和密钥", async () => {
    const audio = new TestAudio();
    const fetcher = vi.fn(async () => new Response(new Blob(["neural audio"])));
    vi.stubGlobal("fetch", fetcher);
    vi.stubGlobal(
      "Audio",
      vi.fn(function () {
        return audio;
      }),
    );
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:neural");
    vi.spyOn(URL, "revokeObjectURL");
    const controller = new AbortController();
    await startSpeechPlayback(
      "自然中文",
      {
        ...settings,
        tts: "edge",
        edge_voice: "zh-CN-YunxiNeural",
        tts_api_key: "old-provider-key",
      },
      controller.signal,
      vi.fn(),
    );
    const [, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    const body = JSON.parse(init.body as string);
    expect(body).toMatchObject({
      provider: "edge",
      voice: "zh-CN-YunxiNeural",
      speed: 0.95,
    });
    expect(body).not.toHaveProperty("api_key");
    expect(body).not.toHaveProperty("base_url");
    expect(body).not.toHaveProperty("model");
    expect(speakText).not.toHaveBeenCalled();
    controller.abort();
  });

  it("服务端合成失败时说明原因，不播放另一种声音", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              error: {
                code: "TTS_UNAVAILABLE",
                message: "所选模型不支持语音合成",
              },
            }),
            { status: 502 },
          ),
      ),
    );
    await expect(
      startSpeechPlayback(
        "你好",
        settings,
        new AbortController().signal,
        vi.fn(),
      ),
    ).rejects.toThrow("所选模型不支持语音合成");
    expect(speakText).not.toHaveBeenCalled();
  });

  it("浏览器不支持合成时提供可配置服务的提示", async () => {
    vi.mocked(speechCapabilities).mockReturnValueOnce({
      synthesis: false,
    } as ReturnType<typeof speechCapabilities>);
    await expect(
      startSpeechPlayback(
        "你好",
        { ...settings, tts: "browser" },
        new AbortController().signal,
        vi.fn(),
      ),
    ).rejects.toThrow("浏览器");
  });
});
