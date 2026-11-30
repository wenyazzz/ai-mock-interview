import type {
  AnswerMode,
  ConnectionStatus,
  CurrentTask,
  ServerMessage,
  Turn,
} from "@/modules/interviews/types";

export type TurnState =
  | "ai_speaking"
  | "awaiting_answer"
  | "answering"
  | "submitting"
  | "judging"
  | "thinking"
  | "clarifying"
  | "finalizing_answer"
  | "recoverable_failure"
  | "confirming_control"
  | "waiting_model";
export interface RoomState {
  phase: "lobby" | "connecting" | "live" | "ended" | "error";
  connection: ConnectionStatus;
  sessionVersion: number;
  lastSeq: number;
  turnState: TurnState;
  sessionPhase: string;
  currentTurnId: string | null;
  questionText: string;
  questionKind: string;
  attemptId: string | null;
  attemptStatus: string | null;
  candidateTurnId: string | null;
  submitted: boolean;
  transcript: Turn[];
  elapsedMs: number;
  topicIndex: number;
  topicTotal: number;
  answerMode: AnswerMode;
  pendingAction: string | null;
  waitingStartedAt: string | null;
  retryDeadline: string | null;
  coverageRatio: number;
  reportStatus: string | null;
  reportScope: "full" | "partial" | "brief" | null;
  error: string | null;
  endReason: string | null;
  currentTask: CurrentTask | null;
  thinkingUntil: string | null;
  thinkingExtensions: number;
  finalizationDeadline: string | null;
  clockRunning: boolean;
  systemWaitMs: number;
  wallElapsedMs: number;
  clarificationText: string | null;
  finishAfterReply: boolean;
  pendingControl: PendingControl | null;
  dialogueVersion: string | null;
}
export interface PendingControl {
  id: string;
  action:
    | "thinking"
    | "clarify"
    | "supplement"
    | "self_correction"
    | "transcription_correction";
  source_turn_id: string;
  target_turn_id?: string;
  target_question_turn_id?: string;
  base_revision?: number;
  proposed_content: string;
  confirmation_message: string;
  candidates: {
    turn_id: string;
    question_turn_id: string;
    revision: number;
    content: string;
  }[];
}
export const initialRoomState: RoomState = {
  phase: "lobby",
  connection: "closed",
  sessionVersion: 0,
  lastSeq: 0,
  turnState: "awaiting_answer",
  sessionPhase: "opening",
  currentTurnId: null,
  questionText: "",
  questionKind: "opening",
  attemptId: null,
  attemptStatus: null,
  candidateTurnId: null,
  submitted: false,
  transcript: [],
  elapsedMs: 0,
  topicIndex: 0,
  topicTotal: 0,
  answerMode: "text",
  pendingAction: null,
  waitingStartedAt: null,
  retryDeadline: null,
  coverageRatio: 0,
  reportStatus: null,
  reportScope: null,
  error: null,
  endReason: null,
  currentTask: null,
  thinkingUntil: null,
  thinkingExtensions: 0,
  finalizationDeadline: null,
  clockRunning: true,
  systemWaitMs: 0,
  wallElapsedMs: 0,
  clarificationText: null,
  finishAfterReply: false,
  pendingControl: null,
  dialogueVersion: null,
};
export type RoomAction =
  | { type: "server"; message: ServerMessage }
  | { type: "connection"; status: RoomState["connection"] }
  | { type: "submitting" }
  | { type: "answer_mode"; mode: AnswerMode }
  | { type: "transcript"; turn: Turn }
  | { type: "error"; message: string }
  | { type: "clear_error" };

const str = (value: unknown, fallback: string | null = null): string | null =>
  typeof value === "string" ? value : fallback;
const num = (value: unknown, fallback: number): number =>
  typeof value === "number" ? value : fallback;
const turnStates = new Set([
  "ai_speaking",
  "awaiting_answer",
  "answering",
  "judging",
  "waiting_model",
  "thinking",
  "clarifying",
  "finalizing_answer",
  "recoverable_failure",
  "confirming_control",
]);

export function roomReducer(state: RoomState, action: RoomAction): RoomState {
  if (action.type === "connection")
    return {
      ...state,
      connection: action.status,
      phase:
        state.phase === "lobby" && action.status === "connecting"
          ? "connecting"
          : state.phase,
    };
  if (action.type === "submitting")
    return { ...state, turnState: "submitting", error: null };
  if (action.type === "answer_mode")
    return { ...state, answerMode: action.mode };
  if (action.type === "error") return { ...state, error: action.message };
  if (action.type === "clear_error") return { ...state, error: null };
  if (action.type === "transcript")
    return {
      ...state,
      transcript: state.transcript.some((t) => t.id === action.turn.id)
        ? state.transcript.map((t) =>
            t.id === action.turn.id &&
            (action.turn.revision || 1) >= (t.revision || 1)
              ? action.turn
              : t,
          )
        : [...state.transcript, action.turn],
    };
  const { message } = action;
  if (message.seq && message.seq <= state.lastSeq) return state;
  const d = message.data;
  const version = num(d.session_version, state.sessionVersion);
  if (version < state.sessionVersion)
    return { ...state, lastSeq: Math.max(state.lastSeq, message.seq || 0) };
  let next = {
    ...state,
    sessionVersion: version,
    lastSeq: Math.max(state.lastSeq, message.seq || 0),
  };
  if ("clock_running" in d) next.clockRunning = Boolean(d.clock_running);
  if ("dialogue_version" in d) next.dialogueVersion = str(d.dialogue_version);
  if ("system_wait_ms" in d)
    next.systemWaitMs = num(d.system_wait_ms, next.systemWaitMs);
  if ("wall_elapsed_ms" in d)
    next.wallElapsedMs = num(d.wall_elapsed_ms, next.wallElapsedMs);
  if ("current_task" in d)
    next.currentTask = (d.current_task as CurrentTask | null) || null;
  if ("pending_control" in d)
    next.pendingControl = (d.pending_control as PendingControl | null) || null;
  if ("thinking_until" in d) next.thinkingUntil = str(d.thinking_until);
  if ("thinking_extensions" in d)
    next.thinkingExtensions = num(d.thinking_extensions, 0);
  if ("finalization_deadline" in d)
    next.finalizationDeadline = str(d.finalization_deadline);
  if ("clarification_text" in d)
    next.clarificationText = str(d.clarification_text);
  if ("finish_after_reply" in d)
    next.finishAfterReply = Boolean(d.finish_after_reply);
  if ("closing_after_reply" in d)
    next.finishAfterReply = Boolean(d.closing_after_reply);
  if (
    message.type === "session.snapshot" ||
    message.type === "state.snapshot"
  ) {
    const status = str(d.status);
    const ended = status === "completed" || status === "abandoned";
    const coverage = d.coverage_summary as Record<string, unknown> | undefined;
    const committed = d.attempt_status === "committed";
    next = {
      ...next,
      phase: ended
        ? "ended"
        : status === "ready" || status === "preparing"
          ? "lobby"
          : "live",
      turnState: turnStates.has(String(d.turn_state))
        ? (d.turn_state as TurnState)
        : committed
          ? "judging"
          : "awaiting_answer",
      sessionPhase: str(d.phase, state.sessionPhase)!,
      currentTurnId: str(d.current_turn_id),
      questionText: str(d.question_text, "")!,
      questionKind: str(d.question_kind, "question")!,
      attemptId: str(d.attempt_id),
      attemptStatus: str(d.attempt_status),
      candidateTurnId: str(d.candidate_turn_id),
      submitted: committed,
      transcript: Array.isArray(d.transcript)
        ? (d.transcript as Turn[])
        : state.transcript,
      elapsedMs: num(d.elapsed_ms, state.elapsedMs),
      topicIndex: num(d.topic_index, state.topicIndex),
      topicTotal: num(d.topic_total, state.topicTotal),
      pendingAction: str(d.pending_action),
      waitingStartedAt: str(d.waiting_started_at),
      retryDeadline: str(d.retry_deadline),
      coverageRatio: num(coverage?.ratio, state.coverageRatio),
      endReason: str(d.end_reason),
      error: null,
    };
  } else if (
    message.type === "session.state" ||
    message.type === "control.updated"
  ) {
    next.phase = "live";
    next.turnState = turnStates.has(String(d.turn_state))
      ? (d.turn_state as TurnState)
      : next.turnState;
    next.sessionPhase = str(d.phase, next.sessionPhase)!;
    next.elapsedMs = num(d.elapsed_ms, next.elapsedMs);
    next.topicIndex = num(d.topic_index, next.topicIndex);
    next.topicTotal = num(d.topic_total, next.topicTotal);
  } else if (message.type === "answer.capture_closed") {
    if (d.attempt_id && d.attempt_id !== state.attemptId) return next;
    next.turnState = "finalizing_answer";
    next.clockRunning = false;
  } else if (
    message.type === "question.delta" ||
    message.type === "question.done"
  ) {
    const turnId = str(d.turn_id);
    if (!turnId) return next;
    const isNew = turnId !== state.currentTurnId;
    next.phase = "live";
    next.currentTurnId = turnId;
    next.questionKind = str(d.kind, next.questionKind)!;
    next.questionText =
      message.type === "question.done"
        ? str(d.text, state.questionText)!
        : `${isNew ? "" : state.questionText}${str(d.text, "")}`;
    next.turnState =
      message.type === "question.done" ? "awaiting_answer" : "ai_speaking";
    if (isNew) {
      next.clarificationText = null;
      next.thinkingUntil = null;
      next.finishAfterReply = Boolean(d.finish_after_reply);
      next.attemptId = null;
      next.attemptStatus = null;
      next.candidateTurnId = null;
      next.submitted = false;
      next.error = null;
    }
    if (
      message.type === "question.done" &&
      !next.transcript.some((t) => t.id === turnId)
    )
      next.transcript = [
        ...next.transcript,
        {
          id: turnId,
          seq: message.seq,
          role: "interviewer",
          content: next.questionText,
          kind: next.questionKind,
          topic_id: str(d.topic_id),
          question_turn_id: null,
          attempt_id: null,
          input_mode: null,
          source: null,
          audio_url: null,
          audio_ms: null,
          created_at: new Date().toISOString(),
          interrupted: false,
          revision: 1,
        },
      ];
  } else if (message.type === "answer.started") {
    if (d.question_turn_id && d.question_turn_id !== state.currentTurnId)
      return next;
    if (
      state.attemptStatus === "active" &&
      state.attemptId &&
      d.attempt_id !== state.attemptId
    )
      return next;
    next.turnState = "answering";
    next.attemptId = str(d.attempt_id);
    next.attemptStatus = "active";
    next.submitted = false;
  } else if (message.type === "answer.accepted") {
    if (d.question_turn_id && d.question_turn_id !== state.currentTurnId)
      return next;
    if (state.attemptId && d.attempt_id !== state.attemptId) return next;
    next.turnState = "judging";
    next.attemptId = str(d.attempt_id);
    next.attemptStatus = "committed";
    next.candidateTurnId = str(d.candidate_turn_id);
    next.submitted = true;
  } else if (message.type === "answer.cancelled") {
    if (state.attemptId && d.attempt_id !== state.attemptId) return next;
    next.turnState = "awaiting_answer";
    next.attemptId = null;
    next.attemptStatus = "cancelled";
    next.submitted = false;
  } else if (message.type === "provider.waiting") {
    next.turnState = "waiting_model";
    next.pendingAction = str(d.pending_action);
    next.retryDeadline = str(d.retry_deadline);
    next.waitingStartedAt = str(d.waiting_started_at, next.waitingStartedAt);
    next.error = str(d.message, "模型暂时不可用，已提交回答已保存");
  } else if (message.type === "coverage.updated") {
    const coverage = (d.coverage_summary || d) as Record<string, unknown>;
    next.coverageRatio = num(coverage.ratio, next.coverageRatio);
  } else if (message.type === "session.completed") {
    next.phase = "ended";
    next.endReason = str(d.end_reason);
    next.reportStatus = str(d.report_status, "generating");
  } else if (message.type === "error")
    next.error = str(d.message, "操作未完成，请重试");
  return next;
}
