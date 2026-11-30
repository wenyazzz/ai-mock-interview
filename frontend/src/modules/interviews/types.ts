import type { components } from "@/shared/contracts/generated/api";
import type { ServerMessageOutput } from "@/shared/contracts/generated/ws";
type Schemas = components["schemas"];
export type Stage = "internship" | "campus";

export type InterviewType = "general" | "professional" | "hr";

export type Difficulty = "junior" | "mid" | "senior";

export type Persona = "gentle" | "standard" | "pressure";

export type AnswerMode = "voice" | "text";

export type Interview = Schemas["InterviewOutput"] & {
  experience_mode?: "practice" | "realistic";
  session_kind?: "interview" | "focused_practice";
};

export type Turn = Schemas["TurnOutput"] & { revision?: number };

export interface TaskMaterial {
  id: string;
  version: string;
  title: string;
  language?: string;
  code: string;
  context?: string;
  prompt?: string;
  constraints?: string[];
  inputs?: string[];
  input_conditions?: string[];
  question?: string;
  budget_sec?: number;
  time_budget_sec?: number;
}

export interface CurrentTask {
  topic_id: string;
  material: TaskMaterial;
  revision: string;
  remaining_sec?: number;
  state: "presented" | "working" | "submitted" | "discussion" | "completed";
  submission?: {
    id: string;
    revision: number;
    code: string;
    explanation: string;
    verification_plan: string;
  } | null;
}

export const typeLabels: Record<string, string> = {
  general: "综合面",
  professional: "专业面",
  hr: "HR 面",
};

export const stageLabels: Record<string, string> = {
  campus: "校招",
  internship: "实习",
};

export const difficultyLabels: Record<string, string> = {
  junior: "基础",
  mid: "进阶",
  senior: "挑战",
};

export const personaLabels: Record<string, string> = {
  gentle: "温和引导",
  standard: "标准专业",
  pressure: "高压追问",
};

export const endLabels: Record<string, string> = {
  covered: "考察完成",
  user_end: "主动结束",
  time_limit: "达到时长边界",
  token_limit: "达到调用预算",
  coverage_incomplete: "考察覆盖不足",
  no_progress: "暂未获得有效回答",
  provider_unavailable: "模型服务不可用",
  disconnected: "连接中断",
};

// HTTP operation contracts, aligned with the exported OpenAPI schema.
export type CreateInterviewInput = {
  job_target_id: string;
  resume_id?: string | null;
  knowledge_base_ids?: Array<string>;
  question_ids?: Array<string>;
  use_question_bank?: boolean;
  recruitment_stage: "internship" | "campus";
  type?: "general" | "professional" | "hr";
  duration_min?: 5 | 10 | 15 | 30 | 45;
  session_kind?: "interview" | "focused_practice";
  experience_mode?: "practice" | "realistic";
  source_report_id?: string | null;
  practice_target_index?: number | null;
  difficulty?: "junior" | "mid" | "senior";
  persona?: "gentle" | "standard" | "pressure";
  answer_mode?: "voice" | "text";
  voice?: string;
};
export type CreateInterviewResult = Interview;
export type ListInterviewsParams = {
  cursor?: string | null;
  limit?: number;
  type?: string | null;
  position_id?: string | null;
  status?: string | null;
};
export type ListInterviewsResult = {
  items: Interview[];
  next_cursor: string | null;
};
export type GetInterviewResult = Interview;
export type DeleteInterviewResult = void;
export type GetTranscriptResult = components["schemas"]["TranscriptOutput"];
export type CancelInterviewResult = Interview;
export type EndInterviewInput = { reason?: string };
export type EndInterviewResult = Interview;
export type CreateInterviewTicketInput = {
  purpose?: "interview" | "device_check";
};
export type CreateInterviewTicketResult = components["schemas"]["TicketOutput"];
export type ResumeInterviewInput = {
  request_id: string;
  session_version: number;
  model_config_id?: string | null;
};
export type ResumeInterviewResult = Interview;
export type UploadAnswerAudioResult = components["schemas"]["AudioOutput"];
export type DownloadAnswerAudioResult = Blob;
export type GetInterviewSpeechSettingsResult =
  components["schemas"]["SpeechSettings"];
export type ReviseAnswerInput = {
  base_revision: number;
  content: string;
  reason?: string;
  source?: "user_correction" | "user_confirmed_audio";
  session_version?: number | null;
};
export type ReviseAnswerResult = components["schemas"]["RevisionOutput"];
export type ListAnswerRevisionsParams = {
  limit?: number;
  before?: number | null;
};
export type ListAnswerRevisionsResult = components["schemas"]["RevisionList"];
export type AppendAnswerInput = {
  kind: "supplement" | "self_correction";
  target_question_turn_id: string;
  content: string;
  client_msg_id: string;
  session_version?: number | null;
};
export type AppendAnswerResult = components["schemas"]["AppendOutput"];
export type SubmitTaskInput = {
  client_submission_id: string;
  material_revision: string;
  code?: string;
  explanation: string;
  verification_plan?: string;
};
export type SubmitTaskResult = components["schemas"]["TaskOutput"];
export type ResolveControlInput = {
  decision: "confirm" | "as_answer";
  target_turn_id?: string | null;
  content?: string | null;
};
export type ResolveControlResult = components["schemas"]["ResolveOutput"];
export type CheckTurnCompletionInput = {
  question_turn_id: string;
  attempt_id: string;
  session_version: number;
  transcript: string;
  transcript_revision: number;
};
export type CheckTurnCompletionResult =
  components["schemas"]["CompletionOutput"];
export type CollectTelemetryInput = {
  events: Array<{
    event_id: string;
    stage:
      | "asr"
      | "judge"
      | "question_approval"
      | "tts"
      | "tts_download"
      | "speech_end"
      | "end_confirmed"
      | "response_started"
      | "end_detection"
      | "response_delay";
    status?: "success" | "failure" | "cancelled" | "timeout";
    response_kind?:
      | "normal_question"
      | "clarification"
      | "control_confirmation"
      | "candidate_qa";
    page_session_id: string;
    client_monotonic_ms: number;
    duration_ms?: number | null;
    attempt_id?: string | null;
    question_turn_id?: string | null;
    response_turn_id?: string | null;
    generation_id?: string | null;
    playback_id?: string | null;
  }>;
};
export type CollectTelemetryResult = components["schemas"]["EventReceipt"];
export type GetTelemetryMetricsResult = components["schemas"]["MetricsOutput"];
export type CreateSpeechTicketInput = {
  question_turn_id: string;
  attempt_id: string;
  session_version: number;
};
export type CreateSpeechTicketResult =
  components["schemas"]["SpeechTicketOutput"];

export type ServerMessage = Pick<ServerMessageOutput, "seq"> & {
  type:
    | ServerMessageOutput["type"]
    | "control.updated"
    | "answer.capture_closed"
    | "state.snapshot";
  data: Record<string, unknown>;
};

export type ConnectionStatus =
  "closed" | "connecting" | "open" | "reconnecting";
