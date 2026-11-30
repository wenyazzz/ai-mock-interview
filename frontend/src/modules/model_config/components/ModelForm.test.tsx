// @vitest-environment jsdom

import { ModelForm } from "@/modules/model_config/components/ModelForm";
import type { Provider } from "@/modules/model_config/types";
import { request as api } from "@/shared/request";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/shared/request", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/request")>()),
  request: vi.fn(),
}));
const mockedApi = vi.mocked(api);
const presets = {
  items: [
    {
      id: "custom",
      name: "自定义服务",
      base_url: "",
      model: "",
      requires_key: false,
    },
    {
      id: "deepseek",
      name: "DeepSeek",
      base_url: "https://api.deepseek.com/v1",
      model: "deepseek-chat",
      requires_key: true,
    },
  ],
  next_cursor: null,
};
const provider: Provider = {
  id: "provider-1",
  name: "本地服务",
  preset: "openai",
  base_url: "http://127.0.0.1:3425",
  model: "selected-model",
  api_key_last4: "",
  context_window: null,
  version: 1,
  supports_json: false,
  last_test: null,
  created_at: "2026-11-15T00:00:00Z",
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function mount(existing?: Provider) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ModelForm existing={existing} onSaved={vi.fn()} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  mockedApi.mockReset();
});
afterEach(cleanup);

describe("模型表单从实际服务选择模型", () => {
  it("首次初始化不预填不属于用户服务的模型，允许无 Key 本地地址获取目录", async () => {
    mockedApi.mockResolvedValue(presets);
    mount();
    await waitFor(() =>
      expect(
        screen.getByLabelText("服务商预设").querySelectorAll("option").length,
      ).toBeGreaterThan(1),
    );
    expect((screen.getByLabelText("Base URL") as HTMLInputElement).value).toBe(
      "",
    );
    expect(screen.queryByDisplayValue("deepseek-chat")).toBeNull();
    expect(
      (screen.getByLabelText("服务商预设") as HTMLSelectElement).value,
    ).toBe("custom");
    expect(screen.getByRole("button", { name: "获取模型列表" })).toBeDefined();
  });

  it("修改服务地址后，旧连接测试迟到成功不能重新标记新表单可用", async () => {
    const oldTest = deferred<unknown>();
    mockedApi.mockImplementation((path) =>
      path === "/model-presets" ? Promise.resolve(presets) : oldTest.promise,
    );
    mount(provider);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /^测试连接$/ })).toBeDefined(),
    );
    fireEvent.click(screen.getByRole("button", { name: /^测试连接$/ }));
    await waitFor(() =>
      expect(mockedApi).toHaveBeenCalledWith(
        "/model-configs/test",
        expect.anything(),
      ),
    );
    fireEvent.change(screen.getByLabelText("Base URL"), {
      target: { value: "http://127.0.0.1:4455" },
    });
    await act(async () => {
      oldTest.resolve({
        ok: true,
        latency_ms: 8,
        message: "旧地址测试成功",
        supports_json: true,
        supports_streaming: true,
        tested_at: "2026-11-15T00:00:00Z",
        test_token: "old-token",
      });
      await oldTest.promise;
    });
    expect(screen.queryByText("旧地址测试成功")).toBeNull();
    expect((screen.getByLabelText("Base URL") as HTMLInputElement).value).toBe(
      "http://127.0.0.1:4455",
    );
    expect(
      screen
        .getByRole("button", { name: /^测试连接$/ })
        .hasAttribute("disabled"),
    ).toBe(false);
  });

  it("明确选择目录模型时采用上下文长度，但超出支持上限的目录值不会造成无法保存", async () => {
    mockedApi.mockImplementation((path) =>
      Promise.resolve(
        path === "/model-presets"
          ? presets
          : {
              base_url: "http://127.0.0.1:3425/v1",
              items: [
                {
                  id: "very-large-context",
                  name: "Large Context",
                  context_window: 5_000_000,
                },
              ],
              next_cursor: null,
            },
      ),
    );
    mount(provider);
    fireEvent.click(screen.getByRole("button", { name: "获取模型列表" }));
    await waitFor(() =>
      expect(
        screen.getByRole("option", { name: /very-large-context/ }),
      ).toBeDefined(),
    );
    expect((screen.getByLabelText("模型名") as HTMLSelectElement).value).toBe(
      "selected-model",
    );
    fireEvent.change(screen.getByLabelText("模型名"), {
      target: { value: "very-large-context" },
    });
    expect(
      (screen.getByLabelText("上下文长度（选填）") as HTMLInputElement).value,
    ).toBe("2000000");
    expect((screen.getByLabelText("Base URL") as HTMLInputElement).value).toBe(
      "http://127.0.0.1:3425/v1",
    );
  });
});
