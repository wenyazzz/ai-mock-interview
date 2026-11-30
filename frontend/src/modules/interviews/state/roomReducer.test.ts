import {
  initialRoomState,
  roomReducer,
  type RoomState,
} from "@/modules/interviews/state/roomReducer";
import { describe, expect, it } from "vitest";

describe("面试间服务器状态恢复", () => {
  it("思考与录音收尾恢复同一作答，系统等待暂停显示计时", () => {
    const current: RoomState = {
      ...initialRoomState,
      phase: "live",
      currentTurnId: "q1",
      attemptId: "a1",
      attemptStatus: "active",
    };
    const thinking = roomReducer(current, {
      type: "server",
      message: {
        type: "session.snapshot",
        seq: 1,
        data: {
          status: "in_progress",
          turn_state: "thinking",
          current_turn_id: "q1",
          attempt_id: "a1",
          attempt_status: "active",
          thinking_until: "2026-11-17T10:00:30Z",
          clock_running: true,
        },
      },
    });
    expect(thinking.turnState).toBe("thinking");
    expect(thinking.attemptId).toBe("a1");
    const finalized = roomReducer(thinking, {
      type: "server",
      message: {
        type: "answer.capture_closed",
        seq: 2,
        data: {
          attempt_id: "a1",
          finalization_deadline: "2026-11-17T10:00:50Z",
        },
      },
    });
    expect(finalized.turnState).toBe("finalizing_answer");
    expect(finalized.clockRunning).toBe(false);
    expect(finalized.submitted).toBe(false);
    const late = roomReducer(finalized, {
      type: "server",
      message: {
        type: "answer.capture_closed",
        seq: 3,
        data: { attempt_id: "old" },
      },
    });
    expect(late.attemptId).toBe("a1");
  });
  it("收到同版本的新问题增量仍然接收，并按序号去重", () => {
    let state: RoomState = {
      ...initialRoomState,
      phase: "live",
      sessionVersion: 4,
      lastSeq: 10,
      currentTurnId: "q1",
      questionText: "请解释",
    };
    state = roomReducer(state, {
      type: "server",
      message: {
        type: "question.delta",
        seq: 11,
        data: { session_version: 4, turn_id: "q1", text: "缓存" },
      },
    });
    state = roomReducer(state, {
      type: "server",
      message: {
        type: "question.delta",
        seq: 11,
        data: { session_version: 4, turn_id: "q1", text: "缓存" },
      },
    });
    expect(state.questionText).toBe("请解释缓存");
  });

  it("提交回执丢失后用 committed 快照恢复成功状态，禁止重新作答", () => {
    const state = roomReducer(initialRoomState, {
      type: "server",
      message: {
        type: "session.snapshot",
        seq: 20,
        data: {
          status: "in_progress",
          turn_state: "judging",
          session_version: 8,
          current_turn_id: "q2",
          attempt_id: "a2",
          attempt_status: "committed",
          candidate_turn_id: "c2",
          transcript: [],
        },
      },
    });
    expect(state.attemptStatus).toBe("committed");
    expect(state.candidateTurnId).toBe("c2");
    expect(state.turnState).toBe("judging");
    expect(state.submitted).toBe(true);
  });

  it("旧版本快照不能让新的问题回退", () => {
    const current = {
      ...initialRoomState,
      sessionVersion: 10,
      lastSeq: 40,
      currentTurnId: "q4",
      questionText: "最新问题",
    };
    const state = roomReducer(current, {
      type: "server",
      message: {
        type: "session.snapshot",
        seq: 41,
        data: {
          session_version: 9,
          current_turn_id: "q3",
          question_text: "旧问题",
        },
      },
    });
    expect(state.currentTurnId).toBe("q4");
    expect(state.questionText).toBe("最新问题");
  });

  it("旧问题的增量不能加入已完成的新问题", () => {
    const current = {
      ...initialRoomState,
      phase: "live" as const,
      sessionVersion: 8,
      lastSeq: 30,
      currentTurnId: "q3",
      questionText: "新问题",
    };
    const state = roomReducer(current, {
      type: "server",
      message: {
        type: "question.delta",
        seq: 31,
        data: { session_version: 7, turn_id: "q2", text: "旧内容" },
      },
    });
    expect(state.questionText).toBe("新问题");
  });

  it("断线只标记正在同步，不能推断回答未保存", () => {
    const current = {
      ...initialRoomState,
      phase: "live" as const,
      turnState: "submitting" as const,
      attemptId: "a1",
    };
    const state = roomReducer(current, {
      type: "connection",
      status: "reconnecting",
    });
    expect(state.turnState).toBe("submitting");
    expect(state.connection).toBe("reconnecting");
  });

  it("模型故障显示已保存回答并保留服务器给出的等待期限", () => {
    const current = {
      ...initialRoomState,
      phase: "live" as const,
      submitted: true,
      candidateTurnId: "c1",
    };
    const state = roomReducer(current, {
      type: "server",
      message: {
        type: "provider.waiting",
        seq: 8,
        data: {
          session_version: 5,
          pending_action: "interviewer",
          retry_deadline: "2026-11-15T04:00:00Z",
          message: "模型暂不可用",
        },
      },
    });
    expect(state.turnState).toBe("waiting_model");
    expect(state.submitted).toBe(true);
    expect(state.retryDeadline).toBe("2026-11-15T04:00:00Z");
  });

  it("带最新版本的旧问题提交回执不能锁住下一题", () => {
    const current = {
      ...initialRoomState,
      phase: "live" as const,
      sessionVersion: 12,
      lastSeq: 55,
      currentTurnId: "q5",
      questionText: "下一题",
      attemptId: "a5",
      attemptStatus: "active",
      turnState: "answering" as const,
    };
    const next = roomReducer(current, {
      type: "server",
      message: {
        type: "answer.accepted",
        seq: 56,
        data: {
          session_version: 12,
          question_turn_id: "q4",
          attempt_id: "a4",
          candidate_turn_id: "c4",
        },
      },
    });
    expect(next.turnState).toBe("answering");
    expect(next.attemptId).toBe("a5");
    expect(next.submitted).toBe(false);
  });

  it("未提交作答失效后可以确认同一问题的新作答", () => {
    const current: RoomState = {
      ...initialRoomState,
      phase: "live",
      currentTurnId: "q5",
      sessionVersion: 13,
      attemptId: "old-attempt",
      attemptStatus: "invalidated",
    };
    const next = roomReducer(current, {
      type: "server",
      message: {
        type: "answer.started",
        seq: 60,
        data: {
          question_turn_id: "q5",
          attempt_id: "new-attempt",
          session_version: 14,
        },
      },
    });
    expect(next.attemptId).toBe("new-attempt");
    expect(next.attemptStatus).toBe("active");
    expect(next.turnState).toBe("answering");
  });
});
