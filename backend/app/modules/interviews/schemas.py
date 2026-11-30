from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_INTERVAL_MS = 30 * 60 * 1000

Identifier = Annotated[str, Field(min_length=1, max_length=100, pattern="^[A-Za-z0-9_.:-]+$")]

ResponseKind = Literal["normal_question", "clarification", "control_confirmation", "candidate_qa"]

Status = Literal["success", "failure", "cancelled", "timeout"]

Stage = Literal[
    "asr",
    "judge",
    "question_approval",
    "tts",
    "tts_download",
    "speech_end",
    "end_confirmed",
    "response_started",
    "end_detection",
    "response_delay",
]


class CoverageDimension(BaseModel):
    key: str
    label: str
    status: str


class CoverageSummary(BaseModel):
    assessed_topics: int = 0
    planned_min_topics: int = 0
    ratio: float = 0
    dimensions: list[CoverageDimension] = Field(default_factory=list)
    required_depth_satisfied: bool = False


class InterviewOutput(BaseModel):
    id: str
    job_target_id: str | None = None
    resume_id: str | None = None
    knowledge_base_ids: list[str] = Field(default_factory=list)
    knowledge_base_names: list[str] = Field(default_factory=list)
    use_question_bank: bool = False
    status: Literal[
        "preparing",
        "ready",
        "in_progress",
        "completed",
        "failed",
        "expired",
        "cancelled",
        "abandoned",
    ]
    resource_version: int
    recruitment_stage: Literal["internship", "campus"]
    type: Literal["general", "professional", "hr"]
    duration_min: int
    difficulty: Literal["junior", "mid", "senior"]
    persona: Literal["gentle", "standard", "pressure"]
    answer_mode: Literal["voice", "text"]
    voice: str
    session_kind: str = "interview"
    experience_mode: str = "practice"
    capability_plan: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str
    started_at: str | None = None
    ended_at: str | None = None
    end_reason: str | None = None
    error_message: str | None = None
    position_name: str
    position_category: str
    company: str
    resume_name: str | None = None
    elapsed_ms: int
    models: dict[str, str | None]
    coverage_summary: CoverageSummary
    report_status: Literal["generating", "ready", "failed"] | None = None
    report_scope: Literal["full", "partial", "brief"] | None = None
    overall_score: int | None = None
    grade: str | None = None


class InterviewList(BaseModel):
    items: list[InterviewOutput]
    next_cursor: str | None = None


class TurnOutput(BaseModel):
    id: str
    seq: int
    role: Literal["interviewer", "candidate"]
    topic_id: str | None = None
    question_turn_id: str | None = None
    attempt_id: str | None = None
    kind: str
    content: str
    revision: int = 1
    original_content: str | None = None
    input_mode: Literal["voice", "text"] | None = None
    source: str | None = None
    audio_ms: int | None = None
    audio_url: str | None = None
    created_at: str
    interrupted: bool = False
    supersedes_turn_id: str | None = None


class TranscriptOutput(BaseModel):
    items: list[TurnOutput]


class TicketOutput(BaseModel):
    ticket: str


class AudioOutput(BaseModel):
    audio_url: str


class TextOutput(BaseModel):
    text: str


class SnapshotOutput(BaseModel):
    dialogue_version: str | None = None
    pending_control: dict[str, Any] | None = None
    current_task: dict[str, Any] | None = None
    thinking_until: str | None = None
    thinking_extensions: int = 0
    finalization_deadline: str | None = None
    clock_running: bool = True
    system_wait_ms: int = 0
    wall_elapsed_ms: int = 0
    blocking_reason: str | None = None
    clarification_text: str | None = None
    closing_after_reply: bool = False
    session_kind: str = "interview"
    experience_mode: str = "practice"
    interview_id: str
    status: str
    phase: str
    turn_state: str
    session_version: int
    current_turn_id: str | None = None
    question_text: str
    question_kind: str
    attempt_id: str | None = None
    attempt_status: str | None = None
    candidate_turn_id: str | None = None
    transcript: list[TurnOutput]
    elapsed_ms: int
    duration_min: int
    topic_index: int
    topic_total: int
    answer_mode: Literal["voice", "text"]
    coverage_summary: CoverageSummary
    pending_action: str | None = None
    waiting_started_at: str | None = None
    retry_deadline: str | None = None
    error_message: str | None = None


class AcknowledgementOutput(BaseModel):
    client_msg_id: str
    question_turn_id: str
    attempt_id: str
    session_version: int
    candidate_turn_id: str | None = None


class QuestionEventOutput(BaseModel):
    finish_after_reply: bool = False
    generation_id: str | None = None
    turn_id: str
    text: str
    kind: str
    session_version: int


class ServerMessageOutput(BaseModel):
    type: str
    seq: int
    data: SnapshotOutput | AcknowledgementOutput | QuestionEventOutput | dict[str, Any]


class ClientMessageInput(BaseModel):
    type: str
    client_msg_id: str
    data: dict[str, Any]


class InterviewInput(BaseModel):
    job_target_id: str
    resume_id: str | None = None
    knowledge_base_ids: list[str] = Field(default_factory=list, max_length=5)
    question_ids: list[str] = Field(default_factory=list, max_length=12)
    use_question_bank: bool = False
    recruitment_stage: Literal["internship", "campus"]
    type: Literal["general", "professional", "hr"] = "general"
    duration_min: Literal[5, 10, 15, 30, 45] = 30
    session_kind: Literal["interview", "focused_practice"] = "interview"
    experience_mode: Literal["practice", "realistic"] = "practice"
    source_report_id: str | None = None
    practice_target_index: int | None = Field(default=None, ge=0, le=2)
    difficulty: Literal["junior", "mid", "senior"] = "junior"
    persona: Literal["gentle", "standard", "pressure"] = "standard"
    answer_mode: Literal["voice", "text"] = "voice"
    voice: str = Field(default="default", max_length=32)

    @model_validator(mode="after")
    def valid_session(self):
        if self.use_question_bank and (not (self.knowledge_base_ids or self.question_ids)):
            raise ValueError("使用题库需要先选择知识库")
        if self.use_question_bank and self.type == "hr":
            raise ValueError("技术题库适用于专业面或综合面")
        if self.session_kind == "focused_practice" and (
            self.knowledge_base_ids or self.question_ids or self.use_question_bank
        ):
            raise ValueError("专项复练沿用来源报告的资料，请勿另选题库")
        if self.session_kind == "focused_practice":
            if (
                self.duration_min not in (5, 10)
                or not self.source_report_id
                or self.practice_target_index is None
            ):
                raise ValueError("专项练习需要来源报告、练习目标，以及 5 或 10 分钟时长")
        elif self.duration_min not in (15, 30, 45):
            raise ValueError("完整面试时长为 15、30 或 45 分钟")
        return self


class ResumeInput(BaseModel):
    request_id: str
    session_version: int
    model_config_id: str | None = None


class TicketInput(BaseModel):
    purpose: Literal["interview", "device_check"] = "interview"


class RevisionInput(BaseModel):
    base_revision: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=12000)
    reason: str = Field(default="转写有误", max_length=500)
    source: Literal["user_correction", "user_confirmed_audio"] = "user_correction"
    session_version: int | None = Field(default=None, ge=1)


class AppendInput(BaseModel):
    kind: Literal["supplement", "self_correction"]
    target_question_turn_id: str
    content: str = Field(min_length=1, max_length=12000)
    client_msg_id: str = Field(min_length=1, max_length=100)
    session_version: int | None = Field(default=None, ge=1)


class RevisionOutput(BaseModel):
    turn_id: str
    revision: int
    base_revision: int
    content: str
    reason: str
    source: str
    created_at: str
    session_version: int | None = None


class AppendOutput(BaseModel):
    turn_id: str
    question_turn_id: str
    revision: int = 1
    status: str = "accepted"
    session_version: int


class RevisionList(BaseModel):
    items: list[RevisionOutput]
    next_cursor: int | None = None


class TaskInput(BaseModel):
    client_submission_id: str = Field(min_length=8, max_length=100)
    material_revision: str = Field(min_length=1, max_length=100)
    code: str = Field(default="", max_length=20000)
    explanation: str = Field(min_length=1, max_length=5000)
    verification_plan: str = Field(default="", max_length=5000)


class TaskOutput(BaseModel):
    id: str
    revision: int
    candidate_turn_id: str
    execution_status: Literal["not_executed"] = "not_executed"


class ResolveInput(BaseModel):
    decision: Literal["confirm", "as_answer"]
    target_turn_id: str | None = Field(default=None, max_length=100)
    content: str | None = Field(default=None, max_length=12000)


class ResolveOutput(BaseModel):
    control_id: str
    decision: str
    session_version: int
    turn_id: str | None = None
    revision: int | None = None


class CompletionInput(BaseModel):
    question_turn_id: str
    attempt_id: str
    session_version: int
    transcript: str = Field(min_length=1, max_length=1500)
    transcript_revision: int = Field(ge=1)


class CompletionOutput(BaseModel):
    decision: Literal["complete", "continue", "thinking", "unknown"]
    transcript_revision: int
    retry_after_ms: int = 2500


class EventInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: Identifier
    stage: Stage
    status: Status = "success"
    response_kind: ResponseKind = "normal_question"
    page_session_id: Identifier
    client_monotonic_ms: float = Field(ge=0, le=7 * 86400 * 1000, allow_inf_nan=False)
    duration_ms: float | None = Field(default=None, ge=0, le=MAX_INTERVAL_MS, allow_inf_nan=False)
    attempt_id: Identifier | None = None
    question_turn_id: Identifier | None = None
    response_turn_id: Identifier | None = None
    generation_id: Identifier | None = None
    playback_id: Identifier | None = None


class EventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[EventInput] = Field(min_length=1, max_length=50)


class EventReceipt(BaseModel):
    accepted: int
    duplicates: int
    dropped: int = 0


class StageMetrics(BaseModel):
    stage: str
    clock_source: str
    response_kind: str
    event_count: int
    sample_count: int
    missing_duration_count: int
    status_counts: dict[str, int]
    p50_ms: float | None = None
    p90_ms: float | None = None
    p95_ms: float | None = None


class MetricsOutput(BaseModel):
    version: str = "timing_v1"
    total_events: int
    stages: list[StageMetrics]
    paired_intervals: int = 0
    unpaired_events: int = 0
    clock_policy: str = "同一页面与作答使用浏览器单调时钟；服务端耗时独立统计，不跨时钟相减。"
