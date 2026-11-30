// @vitest-environment jsdom

import { SpeechPanel } from "@/modules/model_config/components/SpeechPanel";
import type {
  ModelCatalog,
  Provider,
  SpeechSettings,
  SpeechSettingsInput,
} from "@/modules/model_config/types";
import { ApiError } from "@/shared/errors";
import { request as api } from "@/shared/request";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/shared/request", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/request")>()),
  request: vi.fn(),
}));
const mockedApi = vi.mocked(api);
const audioPlay = vi.fn(async () => {});
const audioPause = vi.fn();
const fetchAudio = vi.fn<typeof fetch>();

const emptySettings: SpeechSettings = {
  asr: "disabled",
  tts: "disabled",
  asr_config_id: null,
  tts_config_id: null,
  asr_base_url: null,
  tts_base_url: null,
  asr_api_key_last4: "",
  tts_api_key_last4: "",
  asr_model: "whisper-1",
  tts_model: "",
  tts_voice: "alloy",
  tts_speed: 1,
  browser_voice: "default",
  edge_voice: "zh-CN-XiaoxiaoNeural",
};
const catalog: ModelCatalog = {
  base_url: "http://speech.local/v1",
  items: [{ id: "natural-tts", name: "中文自然语音", context_window: null }],
  next_cursor: null,
};
const legacyProvider: Provider = {
  id: "legacy-config",
  name: "已有网关",
  preset: "openai",
  base_url: "http://legacy.local/v1",
  model: "chat-model",
  api_key_last4: "abcd",
  context_window: null,
  version: 1,
  supports_json: true,
  last_test: null,
  created_at: "2026-11-15T00:00:00Z",
};

function renderPanel(
  settings: SpeechSettings = emptySettings,
  providers: Provider[] = [],
  discover: () => Promise<ModelCatalog> = () => Promise.resolve(catalog),
) {
  let saved = settings;
  mockedApi.mockImplementation((path, options) => {
    if (path === "/speech-settings" && options?.method === "PUT") {
      const input = JSON.parse(String(options.body)) as SpeechSettingsInput;
      const { asr_api_key, tts_api_key, ...publicInput } = input;
      saved = {
        ...publicInput,
        asr_api_key_last4: asr_api_key?.slice(-4) || "",
        tts_api_key_last4: tts_api_key?.slice(-4) || "",
      };
      return Promise.resolve(saved);
    }
    if (path === "/speech-settings") return Promise.resolve(saved);
    if (path === "/model-configs")
      return Promise.resolve({ items: providers, next_cursor: null });
    if (path === "/voices")
      return Promise.resolve({
        items: [{ id: "alloy", name: "Alloy" }],
        next_cursor: null,
      });
    if (path === "/model-configs/discover") return discover();
    return Promise.reject(new Error(`Unexpected request ${path}`));
  });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <SpeechPanel />
    </QueryClientProvider>,
  );
  return client;
}

beforeEach(() => {
  mockedApi.mockReset();
  fetchAudio.mockReset();
  audioPlay.mockClear();
  audioPause.mockClear();
  vi.stubGlobal("fetch", fetchAudio);
  fetchAudio.mockResolvedValue(
    new Response(new Blob(["test-audio"], { type: "audio/mpeg" }), {
      status: 200,
    }),
  );
  vi.stubGlobal(
    "Audio",
    class {
      onended: (() => void) | null = null;
      onerror: (() => void) | null = null;
      play = audioPlay;
      pause = audioPause;
    },
  );
  vi.stubGlobal(
    "URL",
    Object.assign(URL, {
      createObjectURL: vi.fn(() => "blob:speech-preview"),
      revokeObjectURL: vi.fn(),
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("语音独立配置与真实试听请求", () => {
  it("等待目录返回时编辑的音色和语速在采用兼容地址后仍然保留", async () => {
    let resolve!: (value: ModelCatalog) => void;
    const pending = new Promise<ModelCatalog>((done) => {
      resolve = done;
    });
    renderPanel(emptySettings, [], () => pending);
    const tts = await screen.findByRole("region", { name: "面试官播报" });
    fireEvent.change(within(tts).getByLabelText("处理方式"), {
      target: { value: "openai" },
    });
    fireEvent.change(within(tts).getByLabelText("Base URL"), {
      target: { value: "http://speech.local" },
    });
    fireEvent.click(within(tts).getByRole("button", { name: "获取模型列表" }));
    await waitFor(() =>
      expect(
        mockedApi.mock.calls.some(
          ([path]) => path === "/model-configs/discover",
        ),
      ).toBe(true),
    );
    fireEvent.change(within(tts).getByLabelText("音色"), {
      target: { value: "custom" },
    });
    fireEvent.change(within(tts).getByLabelText("自定义音色 ID"), {
      target: { value: "edited-voice" },
    });
    fireEvent.change(within(tts).getByLabelText("语速"), {
      target: { value: "0.85" },
    });
    await act(async () => {
      resolve(catalog);
      await pending;
    });
    expect(
      (within(tts).getByLabelText("Base URL") as HTMLInputElement).value,
    ).toBe("http://speech.local/v1");
    expect(
      (within(tts).getByLabelText("自定义音色 ID") as HTMLInputElement).value,
    ).toBe("edited-voice");
    expect((within(tts).getByLabelText("语速") as HTMLInputElement).value).toBe(
      "0.85",
    );
  });

  it("没有聊天配置也能选择独立合成模型，试听当前草稿并在保存后清除明文密钥", async () => {
    renderPanel();
    const tts = await screen.findByRole("region", { name: "面试官播报" });
    fireEvent.change(within(tts).getByLabelText("处理方式"), {
      target: { value: "openai" },
    });
    fireEvent.change(within(tts).getByLabelText("Base URL"), {
      target: { value: "http://speech.local" },
    });
    fireEvent.change(within(tts).getByLabelText("API Key"), {
      target: { value: "{{SECRET_kfgwcqi4}}" },
    });
    fireEvent.click(within(tts).getByRole("button", { name: "获取模型列表" }));
    await waitFor(() =>
      expect(
        within(tts).getByRole("option", { name: /natural-tts/ }),
      ).toBeDefined(),
    );
    fireEvent.change(within(tts).getByLabelText("音频模型"), {
      target: { value: "natural-tts" },
    });
    fireEvent.change(within(tts).getByLabelText("音色"), {
      target: { value: "custom" },
    });
    fireEvent.change(within(tts).getByLabelText("自定义音色 ID"), {
      target: { value: "mandarin-natural" },
    });
    fireEvent.change(within(tts).getByLabelText("语速"), {
      target: { value: "0.9" },
    });
    fireEvent.click(within(tts).getByRole("button", { name: "试听当前声音" }));
    await waitFor(() => expect(fetchAudio).toHaveBeenCalledTimes(1));
    const request = fetchAudio.mock.calls[0];
    expect(request[0]).toBe("/api/v1/speech/synthesize");
    expect(JSON.parse(String(request[1]?.body))).toMatchObject({
      base_url: "http://speech.local/v1",
      api_key: "{{SECRET_kfgwcqi4}}",
      model: "natural-tts",
      voice: "mandarin-natural",
      speed: 0.9,
    });
    expect(JSON.parse(String(request[1]?.body))).not.toHaveProperty(
      "config_id",
    );
    await waitFor(() => expect(audioPlay).toHaveBeenCalledOnce());
    fireEvent.click(screen.getByRole("button", { name: "保存语音设置" }));
    await waitFor(() => expect(screen.getByText("已保存")).toBeDefined());
    expect(
      (within(tts).getByLabelText(/API Key/) as HTMLInputElement).value,
    ).toBe("");
    expect(screen.queryByDisplayValue("{{SECRET_kfgwcqi4}}")).toBeNull();
    expect(within(tts).getByText(/已保存尾号/)).toBeDefined();
    expect(audioPause).toHaveBeenCalled();
  });

  it("从已有独立服务切换到复用连接时，目录和试听都使用该连接而不会带走旧地址或密钥", async () => {
    renderPanel(
      {
        ...emptySettings,
        tts: "openai",
        tts_base_url: "http://independent.local/v1",
        tts_api_key_last4: "oldk",
        tts_model: "independent-tts",
      },
      [legacyProvider],
    );
    const tts = await screen.findByRole("region", { name: "面试官播报" });
    await waitFor(() =>
      expect(
        within(tts).getByRole("option", { name: "复用 已有网关 的连接" }),
      ).toBeDefined(),
    );
    fireEvent.change(within(tts).getByLabelText("服务连接"), {
      target: { value: "legacy-config" },
    });
    expect(within(tts).queryByLabelText("Base URL")).toBeNull();
    fireEvent.click(within(tts).getByRole("button", { name: "获取模型列表" }));
    await waitFor(() =>
      expect(
        within(tts).getByRole("option", { name: /natural-tts/ }),
      ).toBeDefined(),
    );
    const discoverCall = mockedApi.mock.calls.find(
      ([path]) => path === "/model-configs/discover",
    );
    expect(JSON.parse(String(discoverCall?.[1]?.body))).toMatchObject({
      id: "legacy-config",
    });
    expect(JSON.parse(String(discoverCall?.[1]?.body))).not.toHaveProperty(
      "base_url",
    );
    expect(JSON.parse(String(discoverCall?.[1]?.body))).not.toHaveProperty(
      "preset",
    );
    fireEvent.change(within(tts).getByLabelText("音频模型"), {
      target: { value: "natural-tts" },
    });
    fireEvent.click(within(tts).getByRole("button", { name: "试听当前声音" }));
    await waitFor(() => expect(fetchAudio).toHaveBeenCalledTimes(1));
    const synthesis = JSON.parse(String(fetchAudio.mock.calls[0][1]?.body));
    expect(synthesis).toMatchObject({
      config_id: "legacy-config",
      model: "natural-tts",
    });
    expect(synthesis).not.toHaveProperty("base_url");
    expect(synthesis).not.toHaveProperty("api_key");
  });

  it("服务明确不支持目录时，手填模型和供应商音色仍能组成有效试听请求", async () => {
    renderPanel(emptySettings, [], () =>
      Promise.reject(
        new ApiError(502, {
          code: "MODEL_DISCOVERY_UNSUPPORTED",
          message: "服务不支持模型目录",
        }),
      ),
    );
    const tts = await screen.findByRole("region", { name: "面试官播报" });
    fireEvent.change(within(tts).getByLabelText("处理方式"), {
      target: { value: "openai" },
    });
    fireEvent.change(within(tts).getByLabelText("Base URL"), {
      target: { value: "http://speech-without-directory.local/v1" },
    });
    fireEvent.click(within(tts).getByRole("button", { name: "获取模型列表" }));
    await waitFor(() =>
      expect(
        within(tts).getByRole("button", { name: /手动填写模型名/ }),
      ).toBeDefined(),
    );
    fireEvent.click(
      within(tts).getByRole("button", { name: /手动填写模型名/ }),
    );
    fireEvent.change(within(tts).getByLabelText("音频模型"), {
      target: { value: "vendor-voice-model" },
    });
    fireEvent.change(within(tts).getByLabelText("音色"), {
      target: { value: "custom" },
    });
    fireEvent.change(within(tts).getByLabelText("自定义音色 ID"), {
      target: { value: "xiaoqing" },
    });
    fireEvent.click(within(tts).getByRole("button", { name: "试听当前声音" }));
    await waitFor(() => expect(fetchAudio).toHaveBeenCalledTimes(1));
    expect(JSON.parse(String(fetchAudio.mock.calls[0][1]?.body))).toMatchObject(
      {
        base_url: "http://speech-without-directory.local/v1",
        model: "vendor-voice-model",
        voice: "xiaoqing",
        speed: 1,
      },
    );
    await waitFor(() => expect(audioPlay).toHaveBeenCalledOnce());
  });
});
