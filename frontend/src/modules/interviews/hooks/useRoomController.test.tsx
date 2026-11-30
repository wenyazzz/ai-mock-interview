// @vitest-environment jsdom

import { useRoomController } from "@/modules/interviews/hooks/useRoomController";
import type { RoomState } from "@/modules/interviews/state/roomReducer";
import type { ServerMessage } from "@/modules/interviews/types";
import { request as api } from "@/shared/request";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/shared/request", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/request")>()),
  request: vi.fn(),
}));
const sockets = vi.hoisted(
  () =>
    [] as {
      message: (message: ServerMessage) => void;
      connection: (status: RoomState["connection"]) => void;
      request: ReturnType<typeof vi.fn>;
    }[],
);
vi.mock("@/modules/interviews/runtime/InterviewSocket", () => ({
  InterviewSocket: class {
    request = vi.fn();
    constructor(
      _id: string,
      message: (message: ServerMessage) => void,
      connection: (status: RoomState["connection"]) => void,
    ) {
      sockets.push({ message, connection, request: this.request });
    }
    async connect() {}
    close() {}
    send() {
      return true;
    }
  },
}));
const mockedApi = vi.mocked(api);

function mount(id = "interview-1") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return renderHook(() => useRoomController(id), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

async function connect(count = 1) {
  await waitFor(() => expect(sockets).toHaveLength(count));
  const socket = sockets.at(-1)!;
  act(() => socket.connection("open"));
  return socket;
}

function snapshot(
  turnId: string,
  seq = 1,
  extra: Record<string, unknown> = {},
) {
  act(() =>
    sockets.at(-1)!.message({
      type: "session.snapshot",
      seq,
      data: {
        status: "in_progress",
        current_turn_id: turnId,
        question_text: `问题 ${turnId}`,
        turn_state: "answering",
        attempt_id: `attempt-${turnId}`,
        attempt_status: "active",
        session_version: seq,
        ...extra,
      },
    }),
  );
}

beforeEach(() => {
  sockets.length = 0;
  sessionStorage.clear();
  mockedApi.mockReset();
  mockedApi.mockImplementation((path) => {
    if (path === "/me")
      return Promise.resolve({ settings: { auto_record: false } });
    if (path.endsWith("/speech-settings"))
      return Promise.resolve({ tts: "disabled" });
    if (path.endsWith("/transcript")) return Promise.resolve({ items: [] });
    if (path.endsWith("/telemetry")) return Promise.resolve({});
    return Promise.resolve({ status: "in_progress", answer_mode: "text" });
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("文字草稿按面试和题目恢复", () => {
  it("刷新等待当前题目后恢复草稿，清除旧题并保留其他面试的草稿", async () => {
    sessionStorage.setItem("answer-draft:interview-1:q1", "上一题的回答");
    sessionStorage.setItem("answer-draft:interview-1:q2", "当前题的草稿");
    sessionStorage.setItem("answer-draft:interview-2:q2", "另一场的草稿");
    const { result, unmount } = mount();
    await connect();
    expect(result.current.draft).toBe("");
    snapshot("q2");
    expect(result.current.draft).toBe("当前题的草稿");
    expect(sessionStorage.getItem("answer-draft:interview-1:q1")).toBeNull();
    expect(sessionStorage.getItem("answer-draft:interview-2:q2")).toBe(
      "另一场的草稿",
    );
    act(() => result.current.updateDraft("继续编辑"));
    expect(sessionStorage.getItem("answer-draft:interview-1:q2")).toBe(
      "继续编辑",
    );
    unmount();
    const refreshed = mount();
    await connect(2);
    snapshot("q2");
    expect(refreshed.result.current.draft).toBe("继续编辑");
  });

  it("提交回执丢失后重连到下一题，不带入上一题内容或旧存储格式", async () => {
    sessionStorage.setItem("answer-draft:interview-1", "不知题目的旧草稿");
    const { result } = mount();
    const socket = await connect();
    snapshot("q1");
    act(() => result.current.updateDraft("已经发出的回答"));
    socket.request.mockRejectedValueOnce(
      new Error("连接中断，正在确认回答是否保存"),
    );
    await act(() => result.current.submitText());
    expect(socket.request).toHaveBeenCalledWith(
      "answer.text",
      expect.objectContaining({
        question_turn_id: "q1",
        text: "已经发出的回答",
        source: "typed",
      }),
      "answer.accepted",
      20_000,
    );
    expect(result.current.draft).toBe("已经发出的回答");
    act(() => socket.connection("reconnecting"));
    snapshot("q2", 2);
    expect(result.current.draft).toBe("");
    expect(sessionStorage.getItem("answer-draft:interview-1:q1")).toBeNull();
    expect(sessionStorage.getItem("answer-draft:interview-1")).toBeNull();
    act(() => result.current.updateDraft("下一题的新草稿"));
    snapshot("q2", 3);
    expect(result.current.draft).toBe("下一题的新草稿");
  });

  it.each(["answer.accepted", "session.snapshot", "state.snapshot"] as const)(
    "%s 确认已提交后清空草稿，刷新不会再次恢复",
    async (type) => {
      const { result, unmount } = mount();
      const socket = await connect();
      snapshot("q1");
      act(() => result.current.updateDraft("已经保存的回答"));
      act(() =>
        socket.message({
          type,
          seq: 2,
          data: {
            status: "in_progress",
            session_version: 2,
            question_turn_id: "q1",
            current_turn_id: "q1",
            attempt_id: "attempt-q1",
            attempt_status: "committed",
            candidate_turn_id: "candidate-1",
          },
        }),
      );
      expect(result.current.state.submitted).toBe(true);
      expect(result.current.draft).toBe("");
      expect(sessionStorage.getItem("answer-draft:interview-1:q1")).toBeNull();
      unmount();
      const refreshed = mount();
      await connect(2);
      snapshot("q2");
      expect(refreshed.result.current.draft).toBe("");
    },
  );

  it("流式切题清空旧草稿，同题重连保留编辑，迟到的旧回执不能清掉新草稿", async () => {
    const { result } = mount();
    const socket = await connect();
    snapshot("q1");
    act(() => result.current.updateDraft("第一题草稿"));
    act(() =>
      socket.message({
        type: "question.delta",
        seq: 2,
        data: {
          session_version: 2,
          turn_id: "q2",
          text: "第二题",
        },
      }),
    );
    expect(result.current.draft).toBe("");
    act(() => result.current.updateDraft("第二题草稿"));
    act(() =>
      socket.message({
        type: "answer.accepted",
        seq: 3,
        data: {
          session_version: 2,
          question_turn_id: "q1",
          attempt_id: "attempt-q1",
        },
      }),
    );
    expect(result.current.draft).toBe("第二题草稿");
    snapshot("q2", 4);
    act(() =>
      socket.message({
        type: "answer.accepted",
        seq: 5,
        data: {
          session_version: 4,
          question_turn_id: "q2",
          attempt_id: "wrong-attempt",
        },
      }),
    );
    expect(result.current.draft).toBe("第二题草稿");
    expect(sessionStorage.getItem("answer-draft:interview-1:q2")).toBe(
      "第二题草稿",
    );
  });

  it("服务端结束面试后清除未提交草稿", async () => {
    const { result } = mount();
    const socket = await connect();
    snapshot("q1");
    act(() => result.current.updateDraft("未提交草稿"));
    act(() => socket.message({ type: "session.completed", seq: 2, data: {} }));
    expect(result.current.draft).toBe("");
    expect(sessionStorage.getItem("answer-draft:interview-1:q1")).toBeNull();
  });

  it("存储不可用仍可编辑，同题重连保留内存草稿，切题清空", async () => {
    for (const method of ["getItem", "setItem", "removeItem"] as const) {
      vi.spyOn(Storage.prototype, method).mockImplementation(() => {
        throw new DOMException("Storage unavailable", "SecurityError");
      });
    }
    const { result } = mount();
    await connect();
    snapshot("q1");
    act(() => result.current.updateDraft("内存草稿"));
    snapshot("q1", 2);
    expect(result.current.draft).toBe("内存草稿");
    snapshot("q2", 3);
    expect(result.current.draft).toBe("");
    act(() => result.current.updateDraft("新题内存草稿"));
    expect(result.current.draft).toBe("新题内存草稿");
  });
});
