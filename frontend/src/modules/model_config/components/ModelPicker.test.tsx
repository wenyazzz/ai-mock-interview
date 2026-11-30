// @vitest-environment jsdom

import { ModelPicker } from "@/modules/model_config/components/ModelPicker";
import type { ModelCatalog } from "@/modules/model_config/types";
import { ApiError } from "@/shared/errors";
import { request as api } from "@/shared/request";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/shared/request", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/request")>()),
  request: vi.fn(),
}));
const mockedApi = vi.mocked(api);
const catalog: ModelCatalog = {
  base_url: "http://127.0.0.1:3425/v1",
  items: [
    { id: "fast-model", name: "Fast Model", context_window: 32768 },
    { id: "reasoning-model", name: "Reasoning Model", context_window: 131072 },
  ],
  next_cursor: null,
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

beforeEach(() => mockedApi.mockReset());
afterEach(cleanup);

describe("服务模型目录", () => {
  it("无模型名查询目录，采用兼容地址并保留旧选择，搜索后才显式选择", async () => {
    mockedApi.mockResolvedValue(catalog);
    const changed = vi.fn();
    function Harness() {
      const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:3425");
      const [value, setValue] = useState("previous-model");
      return (
        <ModelPicker
          id="picker"
          label="模型名"
          value={value}
          source={{ preset: "custom", base_url: baseUrl, api_key: "" }}
          onResolved={(result) => setBaseUrl(result.base_url)}
          onChange={(model, entry) => {
            changed(model, entry);
            setValue(model);
          }}
        />
      );
    }
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "获取模型列表" }));
    await waitFor(() =>
      expect(screen.getByText(/获取到 2 个模型/)).toBeDefined(),
    );
    expect((screen.getByLabelText("模型名") as HTMLSelectElement).value).toBe(
      "previous-model",
    );
    expect(changed).not.toHaveBeenCalled();
    const body = JSON.parse(String(mockedApi.mock.calls[0][1]?.body));
    expect(body).toMatchObject({
      preset: "custom",
      base_url: "http://127.0.0.1:3425",
      api_key: "",
    });
    expect(body).not.toHaveProperty("model");
    fireEvent.change(screen.getByLabelText("搜索模型名"), {
      target: { value: "reasoning" },
    });
    expect(
      screen.queryByRole("option", { name: "Fast Model · fast-model" }),
    ).toBeNull();
    fireEvent.change(screen.getByLabelText("模型名"), {
      target: { value: "reasoning-model" },
    });
    expect(changed).toHaveBeenCalledWith("reasoning-model", catalog.items[1]);
  });

  it("来源修改后清空目录，旧请求晚到不能恢复旧目录或覆盖新地址", async () => {
    const old = deferred<ModelCatalog>();
    mockedApi.mockReturnValue(old.promise);
    const resolved = vi.fn();
    const props = {
      id: "picker",
      label: "模型名",
      value: "",
      onChange: vi.fn(),
      onResolved: resolved,
    };
    const view = render(
      <ModelPicker
        {...props}
        source={{ preset: "custom", base_url: "http://old.local" }}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "获取模型列表" }));
    await waitFor(() => expect(mockedApi).toHaveBeenCalledTimes(1));
    const signal = mockedApi.mock.calls[0][1]?.signal;
    view.rerender(
      <ModelPicker
        {...props}
        source={{ preset: "custom", base_url: "http://new.local" }}
      />,
    );
    expect(signal?.aborted).toBe(true);
    await act(async () => {
      old.resolve(catalog);
      await old.promise;
    });
    expect(
      screen.queryByRole("option", { name: "Fast Model · fast-model" }),
    ).toBeNull();
    expect(resolved).not.toHaveBeenCalled();
    expect(
      screen
        .getByRole("button", { name: "获取模型列表" })
        .hasAttribute("disabled"),
    ).toBe(false);
  });

  it("空目录和权限失败不引导猜模型，只有明确不支持目录时允许手填", async () => {
    mockedApi.mockResolvedValueOnce({ ...catalog, items: [] });
    render(
      <ModelPicker
        id="picker"
        label="模型名"
        value=""
        onChange={vi.fn()}
        source={{ base_url: "http://local.service" }}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "获取模型列表" }));
    await waitFor(() =>
      expect(screen.getByText(/服务未返回可用模型/)).toBeDefined(),
    );
    expect(screen.queryByRole("button", { name: /手动填写/ })).toBeNull();
    mockedApi.mockRejectedValueOnce(
      new ApiError(502, { code: "MODEL_API_ERROR", message: "API Key 无效" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "刷新模型列表" }));
    await waitFor(() => expect(screen.getByText("API Key 无效")).toBeDefined());
    expect(screen.queryByRole("button", { name: /手动填写/ })).toBeNull();
    mockedApi.mockRejectedValueOnce(
      new ApiError(502, {
        code: "MODEL_DISCOVERY_UNSUPPORTED",
        message: "服务没有模型目录",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "重试获取" }));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: /手动填写模型名/ }),
      ).toBeDefined(),
    );
    fireEvent.click(screen.getByRole("button", { name: /手动填写模型名/ }));
    expect(screen.getByRole("textbox", { name: "模型名" })).toBeDefined();
  });
});
