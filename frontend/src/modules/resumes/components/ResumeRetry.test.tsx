// @vitest-environment jsdom

import type { Provider } from "@/modules/model_config/types";
import { ResumeDetailPage } from "@/modules/resumes/pages/ResumeDetailPage";
import { ResumesPage } from "@/modules/resumes/pages/ResumesPage";
import type { ParsedResume, Resume } from "@/modules/resumes/types";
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
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/shared/request", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/request")>()),
  request: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () =>
    new URLSearchParams("returnTo=%2Finterviews%2Fnew%3Fstep%3D2"),
}));
const mockedApi = vi.mocked(api);
const parsed: ParsedResume = {
  education: [
    {
      school: "真实大学",
      major: "计算机",
      degree: "本科",
      start: "2023",
      end: "2027",
    },
  ],
  internships: [],
  projects: [
    {
      type: "project",
      name: "课程选课系统",
      role: "开发",
      start: "2025",
      end: "2025",
      description: "负责课程接口和验证",
      outcomes: "通过重复选课测试",
      tech_stack: ["Python"],
    },
  ],
  skills: ["Python"],
};
const failed: Resume = {
  id: "resume-1",
  file_name: "student.pdf",
  mime: "application/pdf",
  size: 1234,
  parse_status: "failed",
  parsed: null,
  is_default: false,
  version: 1,
  confirmed_at: null,
  created_at: "2026-11-15T00:00:00Z",
  error_message: "简历解析模型响应超时",
};
const provider: Provider = {
  id: "parser-2",
  name: "可靠解析模型",
  model: "structured-model",
  preset: "custom",
  base_url: "http://model.local/v1",
  api_key_last4: "",
  version: 1,
  context_window: null,
  supports_json: true,
  last_test: {
    ok: true,
    latency_ms: 8,
    supports_json: true,
    supports_streaming: true,
    supports_response_format: true,
    message: "成功",
    tested_at: "2026-11-15T00:00:00Z",
  },
  created_at: "2026-11-15T00:00:00Z",
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}
function mount(page: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
  return client;
}

beforeEach(() => {
  mockedApi.mockReset();
});
afterEach(cleanup);

describe("简历失败可以复用原文件重试", () => {
  it("详情直接重试只提交原简历 ID，等待期间不能重复发起，返回后继续读取实际解析数据", async () => {
    let resume = failed;
    const pending = deferred<Resume>();
    mockedApi.mockImplementation((path) => {
      if (path === "/resumes/resume-1/retry") return pending.promise;
      if (path === "/resumes/resume-1") return Promise.resolve(resume);
      if (path === "/model-configs")
        return Promise.resolve({ items: [provider], next_cursor: null });
      throw new Error(`Unexpected ${path}`);
    });
    const client = mount(<ResumeDetailPage id="resume-1" />);
    await screen.findByText("简历解析模型响应超时");
    expect(screen.getByText(/不需要.*Embedding/)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "重新解析" }));
    await waitFor(() =>
      expect(
        mockedApi.mock.calls.filter(([path]) => path.endsWith("/retry")),
      ).toHaveLength(1),
    );
    const request = mockedApi.mock.calls.find(([path]) =>
      path.endsWith("/retry"),
    );
    expect(request?.[1]?.method).toBe("POST");
    expect(request?.[1]?.body).toBe("{}");
    expect(
      screen
        .getByRole("button", { name: /正在重新解析/ })
        .hasAttribute("disabled"),
    ).toBe(true);
    resume = {
      ...failed,
      parse_status: "parsing",
      version: 2,
      error_message: null,
    };
    await act(async () => {
      pending.resolve(resume);
      await pending.promise;
    });
    await screen.findByText(/正在解析你的教育/);
    expect(screen.queryByRole("button", { name: "重新解析" })).toBeNull();
    resume = { ...resume, parse_status: "parsed", parsed };
    await act(async () => {
      await client.invalidateQueries({
        queryKey: ["resumes", "resume-1"],
        exact: true,
      });
    });
    await screen.findByDisplayValue("真实大学");
    expect(screen.getByDisplayValue("课程选课系统")).toBeDefined();
    expect(
      screen.getByRole("button", { name: "确认并返回新建面试" }),
    ).toBeDefined();
    expect(mockedApi.mock.calls.some(([path]) => path === "/resumes")).toBe(
      false,
    );
  });

  it("列表更换已测试的解析模型后仍使用原文件，并更新列表为解析中", async () => {
    let resume = failed;
    mockedApi.mockImplementation((path) => {
      if (path === "/resumes")
        return Promise.resolve({ items: [resume], next_cursor: null });
      if (path === "/model-configs")
        return Promise.resolve({
          items: [
            provider,
            { ...provider, id: "untested", name: "尚未测试", last_test: null },
          ],
          next_cursor: null,
        });
      if (path === "/resumes/resume-1/retry") {
        resume = {
          ...failed,
          parse_status: "parsing",
          version: 2,
          error_message: null,
        };
        return Promise.resolve(resume);
      }
      throw new Error(`Unexpected ${path}`);
    });
    mount(<ResumesPage />);
    await screen.findByText("简历解析模型响应超时");
    fireEvent.click(screen.getByRole("button", { name: "更换解析模型" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("option", { name: /可靠解析模型/ });
    const untested = within(dialog).queryByRole("option", { name: /尚未测试/ });
    expect(untested === null || untested.hasAttribute("disabled")).toBe(true);
    fireEvent.change(within(dialog).getByLabelText("解析模型"), {
      target: { value: "parser-2" },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "使用此模型重新解析" }),
    );
    await screen.findByText("解析中");
    const request = mockedApi.mock.calls.find(([path]) =>
      path.endsWith("/retry"),
    );
    expect(JSON.parse(String(request?.[1]?.body))).toEqual({
      model_config_id: "parser-2",
    });
    expect(screen.getByText("student.pdf")).toBeDefined();
  });
});
