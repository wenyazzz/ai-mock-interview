// @vitest-environment jsdom

import { DocumentUpload } from "@/modules/knowledge/components/DocumentUpload";
import { KnowledgeAsk } from "@/modules/knowledge/components/KnowledgeAsk";
import { QuestionEditor } from "@/modules/knowledge/components/QuestionEditor";
import { QuestionsPanel } from "@/modules/knowledge/components/QuestionsPanel";
import { Sources } from "@/modules/knowledge/components/Sources";
import type { KnowledgeQuestion } from "@/modules/knowledge/types";
import { request as api } from "@/shared/request";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/shared/request", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/request")>()),
  request: vi.fn(),
}));
const mockedApi = vi.mocked(api);
const draft: KnowledgeQuestion = {
  id: "question-1",
  knowledge_base_id: "base-1",
  question: "数据库的事务隔离级别解决了哪些并发问题？",
  question_type: "knowledge",
  reference_answer: "不同隔离级别在一致性和并发之间取舍。",
  key_points: ["说明并发异常"],
  scoring_rubric: ["能解释具体异常及其影响"],
  follow_ups: ["可重复读会允许什么并发异常？"],
  source_refs: [
    { chunk_id: "chunk-1", quote: "事务隔离控制并发读取的可见性。" },
  ],
  difficulty: "junior",
  status: "draft",
  version: 1,
  created_at: "2026-11-20T00:00:00Z",
  updated_at: "2026-11-20T00:00:00Z",
};

function mount(element: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={client}>{element}</QueryClientProvider>,
  );
}
beforeEach(() => {
  mockedApi.mockReset();
});
afterEach(cleanup);

describe("知识资料和题库的操作边界", () => {
  it("启用题目必须经过审核确认，提交时只改变状态", async () => {
    mockedApi.mockImplementation(async (path, options) => {
      if (options?.method === "PATCH") return { ...draft, status: "active" };
      if (path.includes("/generations")) return { items: [], total: 0 };
      return { items: [draft], total: 1 };
    });
    mount(<QuestionsPanel baseId="base-1" hasDocuments />);
    fireEvent.click(await screen.findByRole("button", { name: "审核并启用" }));
    const confirm = screen.getByRole("button", {
      name: "确认启用",
    }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    expect(
      mockedApi.mock.calls.filter(([, options]) => options?.method === "PATCH"),
    ).toHaveLength(0);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(mockedApi).toHaveBeenCalledWith(
        "/questions/question-1",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ status: "active", version: 1 }),
        }),
      ),
    );
  });

  it("修改已启用题目保存成草稿，并保留资料引用", async () => {
    mockedApi.mockImplementation(async (_path, options) =>
      options?.method === "PATCH" ? draft : { items: [], total: 0 },
    );
    const saved = vi.fn();
    mount(
      <QuestionEditor
        baseId="base-1"
        existing={{ ...draft, status: "active" }}
        onClose={vi.fn()}
        onSaved={saved}
      />,
    );
    fireEvent.change(screen.getByLabelText("参考答案"), {
      target: { value: "需要结合具体数据库版本解释可见性。" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
    await waitFor(() => expect(saved).toHaveBeenCalledOnce());
    const call = mockedApi.mock.calls.find(
      ([, options]) => options?.method === "PATCH",
    );
    const body = JSON.parse(String(call?.[1]?.body));
    expect(body.status).toBe("draft");
    expect(body.reference_answer).toBe("需要结合具体数据库版本解释可见性。");
    expect(body.source_refs).toEqual(draft.source_refs);
  });

  it("问答资料不足时保留拒答说明，不显示虚假的引用", async () => {
    mockedApi.mockResolvedValue({
      answer: "当前资料没有相关依据，请补充文档。",
      citations: [],
      has_evidence: false,
    });
    mount(<KnowledgeAsk baseId="base-1" hasDocuments />);
    fireEvent.change(screen.getByLabelText("你的问题"), {
      target: { value: "怎样处理没有记录的故障？" },
    });
    fireEvent.click(screen.getByRole("button", { name: "查阅资料并回答" }));
    expect(
      await screen.findByText("当前资料没有相关依据，请补充文档。"),
    ).toBeDefined();
    expect(screen.queryByText("本次引用的资料")).toBeNull();
    expect(
      screen.getByText(
        "本次未找到足以回答的资料。可以补充相关文档后再次提问。",
      ),
    ).toBeDefined();
  });

  it("超出文件大小上限时不发送上传请求", async () => {
    mount(
      <DocumentUpload baseId="base-1" onClose={vi.fn()} onSaved={vi.fn()} />,
    );
    const file = new File(["text"], "guide.txt", { type: "text/plain" });
    Object.defineProperty(file, "size", { value: 6 * 1024 * 1024 });
    fireEvent.change(screen.getByLabelText(/资料文件/), {
      target: { files: [file] },
    });
    fireEvent.submit(
      screen.getByRole("button", { name: "添加资料" }).closest("form")!,
    );
    expect(await screen.findByText("单份资料不能超过 5 MB。")).toBeDefined();
    expect(mockedApi).not.toHaveBeenCalled();
  });

  it("引用内容作为文本显示，非 HTTP 出处不生成链接", async () => {
    mount(
      <Sources
        items={[
          {
            chunk_id: "chunk-1",
            document_id: "doc-1",
            title: "测试资料",
            text: "<script>alert(1)</script>",
            source_url: "javascript:alert(1)",
            source_version: "v1",
            license: "原创",
            score: 1,
          },
        ]}
      />,
    );
    fireEvent.click(screen.getByText("[1] 测试资料 · v1"));
    expect(screen.getByText("<script>alert(1)</script>")).toBeDefined();
    expect(screen.queryByRole("link", { name: "原始出处" })).toBeNull();
    expect(document.querySelector("script")).toBeNull();
  });
});
