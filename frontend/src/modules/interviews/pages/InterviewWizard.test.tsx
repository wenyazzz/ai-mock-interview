import { ResumeChoice } from "@/modules/resumes/components/ResumeChoice";
// @vitest-environment jsdom

import { InterviewWizard } from "@/modules/interviews/pages/InterviewWizard";
import type { Interview } from "@/modules/interviews/types";
import type { Position } from "@/modules/positions/types";
import { UploadDropzone } from "@/modules/resumes/components/UploadDropzone";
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
const navigation = vi.hoisted(() => ({
  search: "step=1",
  push: vi.fn(),
  replace: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => navigation,
  useSearchParams: () => new URLSearchParams(navigation.search),
}));
const mockedApi = vi.mocked(api);
const position: Position = {
  id: "position-1",
  name: "多模态工程师",
  category: "算法",
  description: "开发智能应用",
  skills: ["Python"],
  default_jd:
    "岗位职责：负责视觉数据管线与推理服务。\n任职要求：掌握机器学习基础。\n加分项：参与过 OpenVLA 开源项目，具备机器人实机部署经验。",
  builtin: true,
  enabled: true,
  updated_at: "2026-11-19T00:00:00Z",
};
const original: Interview = {
  id: "original",
  job_target_id: "original-target",
  resume_id: "original-resume",
  status: "failed",
  resource_version: 1,
  recruitment_stage: "internship",
  type: "professional",
  duration_min: 45,
  difficulty: "senior",
  persona: "pressure",
  answer_mode: "text",
  experience_mode: "realistic",
  voice: "original-voice",
  session_kind: "interview",
  use_question_bank: false,
  created_at: "2026-11-19T00:00:00Z",
  position_name: "原始岗位",
  position_category: "其他",
  company: "原始公司",
  elapsed_ms: 0,
  models: {},
  coverage_summary: {
    assessed_topics: 0,
    planned_min_topics: 0,
    ratio: 0,
    dimensions: [],
    required_depth_satisfied: false,
  },
};

function mount() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const page = () => (
    <QueryClientProvider client={client}>
      <InterviewWizard
        ResumeUploader={UploadDropzone}
        ResumeChoice={ResumeChoice}
      />
    </QueryClientProvider>
  );
  const view = render(page());
  return {
    ...view,
    navigate(search: string) {
      navigation.search = search;
      view.rerender(page());
    },
  };
}

function seedUnrelatedDraft() {
  sessionStorage.setItem(
    "interview-draft-v1",
    JSON.stringify({
      stage: "campus",
      source: "jd",
      position_id: "position-1",
      target_id: "unrelated-target",
      title: "无关岗位",
      jd_text: "无关的旧 JD",
      company: "无关公司",
      skills: ["无关技能"],
      summary: "无关考察范围",
      resume_id: null,
      resume_chosen: true,
      experience_mode: "practice",
      completed: 4,
    }),
  );
}

beforeEach(() => {
  sessionStorage.clear();
  navigation.search = "step=1";
  navigation.push.mockReset();
  navigation.replace.mockReset();
  mockedApi.mockReset();
  mockedApi.mockImplementation((path, options) => {
    if (path.startsWith("/knowledge-bases"))
      return Promise.resolve({
        items: [
          {
            id: "kb-1",
            name: "事务资料",
            document_count: 2,
            active_question_count: 3,
          },
        ],
        total: 1,
      });
    if (path === "/positions")
      return Promise.resolve({
        items: [
          position,
          {
            ...position,
            id: "other-position",
            name: "后端开发工程师",
            category: "后端",
            description: "开发业务服务",
            default_jd: "岗位职责：维护订单系统。",
            skills: ["Java"],
          },
          { ...position, id: "disabled", name: "停用岗位", enabled: false },
        ],
      });
    if (path === "/me")
      return Promise.resolve({
        recruitment_stage: "campus",
        settings: {
          default_type: "general",
          default_duration: 30,
          default_difficulty: "junior",
          default_persona: "standard",
          default_answer_mode: "voice",
        },
      });
    if (path === "/resumes")
      return Promise.resolve({
        items: [
          {
            id: "original-resume",
            file_name: "原始简历.pdf",
            parse_status: "confirmed",
            parsed: null,
          },
        ],
      });
    if (path === "/speech-settings")
      return Promise.resolve({ tts: "disabled" });
    if (path === "/model-assignments") {
      const provider = { model: "tested-model", last_test: { ok: true } };
      return Promise.resolve({
        resolved: {
          interviewer: provider,
          judge: provider,
          reporter: provider,
        },
      });
    }
    if (path === "/interviews/original") return Promise.resolve(original);
    if (path === "/job-targets" && options?.method === "POST")
      return Promise.resolve({
        id: "new-target",
        position_id: position.id,
        title: position.name,
        company: "",
        jd_text: position.default_jd,
        parsed: {
          skills: position.skills,
          assessment_summary: position.description,
        },
      });
    if (path.startsWith("/job-targets/") && options?.method === "PATCH")
      return Promise.resolve({});
    if (path === "/interviews" && options?.method === "POST")
      return Promise.resolve({ ...original, id: "new-interview" });
    throw new Error(`Unexpected ${path}`);
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("岗位库搜索与完整 JD", () => {
  it.each(["视觉数据管线", "openvla", "机器人实机部署"])(
    "可通过完整 JD 中的 %s 找到岗位并查看职责和加分项",
    async (query) => {
      mount();
      fireEvent.change(
        await screen.findByRole("textbox", { name: "搜索岗位" }),
        { target: { value: query } },
      );
      const card = screen.getByRole("button", { name: /多模态工程师/ });
      expect(
        screen.queryByRole("button", { name: /后端开发工程师|停用岗位/ }),
      ).toBeNull();
      fireEvent.click(card);
      const jd = screen.getByText(/岗位职责：负责视觉数据管线/);
      expect(jd.textContent).toBe(position.default_jd);
      expect(jd.closest("details")?.open).toBe(true);
      fireEvent.click(screen.getByRole("button", { name: "后端" }));
      expect(
        screen.getByText("没有匹配的岗位，可以粘贴招聘 JD。"),
      ).toBeDefined();
    },
  );

  it("选择岗位后确认区保留完整 JD，返回修改仍可查看", async () => {
    const view = mount();
    fireEvent.click(
      await screen.findByRole("button", { name: /多模态工程师/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: "下一步" }));
    await waitFor(() =>
      expect(navigation.replace).toHaveBeenCalledWith("/interviews/new?step=2"),
    );
    view.navigate("step=2");
    fireEvent.click(screen.getByRole("button", { name: /不使用简历/ }));
    fireEvent.click(screen.getByRole("button", { name: "下一步" }));
    view.navigate("step=3");
    fireEvent.click(screen.getByRole("button", { name: "下一步" }));
    view.navigate("step=4");
    expect(screen.getByText(/岗位职责：负责视觉数据管线/).textContent).toBe(
      position.default_jd,
    );
    view.navigate("step=1");
    expect(
      screen
        .getByRole("button", { name: /多模态工程师/ })
        .getAttribute("aria-pressed"),
    ).toBe("true");
    expect(screen.getByText(/岗位职责：负责视觉数据管线/).textContent).toBe(
      position.default_jd,
    );
  });
});

describe("复用原面试创建", () => {
  it("回填原岗位、简历及全部设置，覆盖无关旧草稿后按原配置创建", async () => {
    seedUnrelatedDraft();
    navigation.search = "repeat=original&step=4";
    const view = mount();
    await screen.findByText("原始岗位");
    expect(screen.getByText("原始简历.pdf")).toBeDefined();
    expect(screen.queryByText(/无关考察范围|无关技能/)).toBeNull();
    view.navigate("repeat=original&step=3");
    for (const label of ["45 分钟", "实战模式", "文字"]) {
      expect(
        screen
          .getByRole("button", { name: label })
          .getAttribute("aria-pressed"),
      ).toBe("true");
    }
    view.navigate("repeat=original&step=1");
    expect(screen.getByText("原始岗位")).toBeDefined();
    expect(
      screen
        .getByRole("button", { name: /多模态工程师/ })
        .getAttribute("aria-pressed"),
    ).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: "下一步" }));
    await waitFor(() =>
      expect(navigation.replace).toHaveBeenCalledWith(
        "/interviews/new?repeat=original&step=2",
      ),
    );
    expect(
      mockedApi.mock.calls.some(([path]) => path.startsWith("/job-targets")),
    ).toBe(false);
    view.navigate("repeat=original&step=4");
    fireEvent.click(screen.getByRole("button", { name: "开始面试" }));
    await waitFor(() =>
      expect(navigation.push).toHaveBeenCalledWith("/room/new-interview"),
    );
    const request = mockedApi.mock.calls.find(
      ([path]) => path === "/interviews",
    );
    expect(JSON.parse(String(request?.[1]?.body))).toEqual({
      job_target_id: "original-target",
      knowledge_base_ids: [],
      use_question_bank: false,
      resume_id: "original-resume",
      recruitment_stage: "internship",
      type: "professional",
      duration_min: 45,
      difficulty: "senior",
      persona: "pressure",
      answer_mode: "text",
      experience_mode: "realistic",
      voice: "original-voice",
    });
    expect(sessionStorage.getItem("interview-draft-v1")).toBeNull();
  });

  it("原岗位目标缺失时回到第 1 步，仍保留简历和面试设置", async () => {
    seedUnrelatedDraft();
    navigation.search = "repeat=original&step=4";
    const handler = mockedApi.getMockImplementation()!;
    mockedApi.mockImplementation((path, options) =>
      path === "/interviews/original"
        ? Promise.resolve({ ...original, job_target_id: null })
        : handler(path, options),
    );
    const view = mount();
    await waitFor(() => expect(navigation.replace).toHaveBeenCalled());
    const destination = new URL(
      navigation.replace.mock.calls.at(-1)![0],
      "http://localhost",
    );
    expect(destination.searchParams.get("step")).toBe("1");
    view.navigate(destination.search.slice(1));
    fireEvent.click(
      await screen.findByRole("button", { name: /多模态工程师/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: "下一步" }));
    await waitFor(() =>
      expect(
        mockedApi.mock.calls.some(([path]) => path === "/job-targets"),
      ).toBe(true),
    );
    view.navigate("step=4");
    expect(screen.getByText("原始简历.pdf")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "开始面试" }));
    await waitFor(() =>
      expect(navigation.push).toHaveBeenCalledWith("/room/new-interview"),
    );
    const request = mockedApi.mock.calls.find(
      ([path]) => path === "/interviews",
    );
    expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({
      job_target_id: "new-target",
      experience_mode: "realistic",
      resume_id: "original-resume",
      duration_min: 45,
    });
  });

  it("原配置读取完成前不允许用旧草稿创建面试", async () => {
    seedUnrelatedDraft();
    navigation.search = "repeat=original&step=4";
    let resolve!: (value: Interview) => void;
    const pending = new Promise<Interview>((done) => {
      resolve = done;
    });
    const handler = mockedApi.getMockImplementation()!;
    mockedApi.mockImplementation((path, options) =>
      path === "/interviews/original" ? pending : handler(path, options),
    );
    mount();
    await waitFor(() =>
      expect(
        mockedApi.mock.calls.some(([path]) => path === "/interviews/original"),
      ).toBe(true),
    );
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(screen.queryByRole("button", { name: "开始面试" })).toBeNull();
    await act(async () => {
      resolve(original);
      await pending;
    });
    await screen.findByText("原始岗位");
  });

  it("读取失败回到岗位设置并显示错误，不沿用无关旧草稿", async () => {
    seedUnrelatedDraft();
    navigation.search = "repeat=original&step=4";
    const handler = mockedApi.getMockImplementation()!;
    mockedApi.mockImplementation((path, options) =>
      path === "/interviews/original"
        ? Promise.reject(new Error("原面试无法读取"))
        : handler(path, options),
    );
    const view = mount();
    await screen.findByText("原面试无法读取");
    const destination = new URL(
      navigation.replace.mock.calls.at(-1)![0],
      "http://localhost",
    );
    expect(destination.searchParams.get("step")).toBe("1");
    view.navigate(destination.search.slice(1));
    expect(screen.queryByDisplayValue("无关的旧 JD")).toBeNull();
    expect(
      screen
        .getByRole("button", { name: /多模态工程师/ })
        .getAttribute("aria-pressed"),
    ).toBe("false");
  });

  it("切换重建来源后，旧请求迟到不会覆盖新的选择", async () => {
    navigation.search = "repeat=original&step=4";
    let resolve!: (value: Interview) => void;
    const pending = new Promise<Interview>((done) => {
      resolve = done;
    });
    const handler = mockedApi.getMockImplementation()!;
    mockedApi.mockImplementation((path, options) => {
      if (path === "/interviews/original") return pending;
      if (path === "/interviews/second")
        return Promise.resolve({
          ...original,
          id: "second",
          position_name: "第二场岗位",
          job_target_id: "second-target",
        });
      return handler(path, options);
    });
    const view = mount();
    await waitFor(() =>
      expect(
        mockedApi.mock.calls.some(([path]) => path === "/interviews/original"),
      ).toBe(true),
    );
    view.navigate("repeat=second&step=4");
    await screen.findByText("第二场岗位");
    await act(async () => {
      resolve(original);
      await pending;
    });
    expect(screen.getByText("第二场岗位")).toBeDefined();
    expect(screen.queryByText("原始岗位")).toBeNull();
  });

  it("浏览器存储不可用时仍可回填并创建", async () => {
    for (const method of ["getItem", "setItem", "removeItem"] as const) {
      vi.spyOn(Storage.prototype, method).mockImplementation(() => {
        throw new DOMException("Storage unavailable", "SecurityError");
      });
    }
    navigation.search = "repeat=original&step=4";
    mount();
    await screen.findByText("原始岗位");
    fireEvent.click(screen.getByRole("button", { name: "开始面试" }));
    await waitFor(() =>
      expect(navigation.push).toHaveBeenCalledWith("/room/new-interview"),
    );
  });
});

describe("知识库面试配置", () => {
  it("从知识库进入后保留选择并在创建时发送题库设置", async () => {
    seedUnrelatedDraft();
    navigation.search = "step=3&knowledge_base_id=kb-1&use_question_bank=true";
    const view = mount();
    const choice = await screen.findByRole("checkbox", { name: /事务资料/ });
    expect((choice as HTMLInputElement).checked).toBe(true);
    expect(
      (
        screen.getByRole("checkbox", {
          name: "优先使用题库中已启用的题目",
        }) as HTMLInputElement
      ).checked,
    ).toBe(true);
    view.navigate("step=4");
    expect(screen.getByText("1 个知识库 · 优先使用已启用题目")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: /开始面试|创建面试/ }));
    await waitFor(() =>
      expect(navigation.push).toHaveBeenCalledWith("/room/new-interview"),
    );
    const request = mockedApi.mock.calls.find(
      ([path, options]) => path === "/interviews" && options?.method === "POST",
    );
    expect(JSON.parse(request![1]!.body as string)).toMatchObject({
      knowledge_base_ids: ["kb-1"],
      use_question_bank: true,
    });
  });
});
