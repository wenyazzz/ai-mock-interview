from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.modules.interviews.service import TurnOutput


class EvidenceOutput(BaseModel):
    revision: int | None = None
    artifact_id: str | None = None
    artifact_revision: int | None = None
    locator: dict[str, Any] | None = None
    turn_id: str
    topic_id: str | None = None
    quote: str
    reason: str
    score: float | None = None


class DimensionOutput(BaseModel):
    key: str
    label: str
    weight: float
    assessment_status: Literal["assessed", "insufficient_evidence", "not_assessed"]
    score: float | None
    comment: str
    evidence: list[EvidenceOutput]


class ReportProgress(BaseModel):
    done: int
    total: int


class CoverageGap(BaseModel):
    dimension: str
    reason: str
    point_id: str | None = None
    required: int | None = None
    actual: int | None = None


class PracticeAssessmentOutput(BaseModel):
    criterion: str
    status: Literal["met", "not_met", "unknown"]
    turn_id: str | None = None
    revision: int | None = None
    quote: str = ""


class ReportCoverage(BaseModel):
    complete: bool = False
    required_point_count: int = 0
    sufficient_point_count: int = 0
    ratio: float = 0
    assessable_topic_count: int = 0
    assessable_topic_counts_by_type: dict[str, int] = Field(default_factory=dict)
    min_topic_count: int = 0
    required_depth_satisfied: bool = False
    unresolved: list[CoverageGap] = Field(default_factory=list)
    evidence_topic_counts: dict[str, int] = Field(default_factory=dict)
    practice_assessments: list[PracticeAssessmentOutput] = Field(default_factory=list)


class InsightOutput(BaseModel):
    topic_id: str
    text: str
    evidence_turn_ids: list[str]
    quote: str


class QuestionReviewOutput(BaseModel):
    topic_id: str
    title: str
    question: str
    questions: list[TurnOutput]
    answers: list[TurnOutput]
    assessment_status: str
    score: float | None
    highlights: list[str]
    issues: list[str]
    key_points: list[str]
    rewrite_example: str
    rewrite_segments: list[dict[str, Any]] = Field(default_factory=list)
    rewrite_status: str | None = None
    rewrite_note: str = ""
    question_depths: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    artifact_evidence: list[dict[str, Any]] = Field(default_factory=list)
    evaluation_notes: list[str] = Field(default_factory=list)


class PracticeOutput(BaseModel):
    kind: Literal["improvement", "coverage_gap"]
    topic_ids: list[str]
    target_dimensions: list[str] = Field(default_factory=list)
    evidence_turn_ids: list[str]
    gap: str
    exercise: str
    success_criteria: list[str]


class ReportOutput(BaseModel):
    session_kind: str = "interview"
    practice_outcome: str | None = None
    practice_target: dict[str, Any] | None = None
    evidence_versions: dict[str, int] = Field(default_factory=dict)
    snapshot_revision: int | None = None
    id: str
    interview_id: str
    status: Literal["generating", "ready", "failed"]
    report_scope: Literal["full", "partial", "brief"] | None = None
    overall_score: int | None = None
    grade: str | None = None
    summary: str
    progress: ReportProgress
    coverage: ReportCoverage
    dimensions: list[DimensionOutput]
    strengths: list[InsightOutput]
    improvements: list[InsightOutput]
    question_reviews: list[QuestionReviewOutput]
    speech_metrics: dict[str, Any] | None = None
    latency_metrics: dict[str, Any] | None = None
    next_steps: list[PracticeOutput]
    rubric_version: str
    evaluator_version: str
    assessment_plan_version: str
    revision: int
    created_at: str
    end_reason: str | None = None
    error_message: str | None = None
    request_id: str | None = None


class FeedbackOutput(BaseModel):
    id: str


class TrendRecord(BaseModel):
    interview_id: str
    date: str
    score: float
    dimensions: list[DimensionOutput]


class TrendGroup(BaseModel):
    key: str
    label: str
    records: list[TrendRecord]


class RecentDimension(BaseModel):
    key: str
    label: str
    score: float
    assessment_status: str
    group_label: str
    record_count: int


class TrendOutput(BaseModel):
    groups: list[TrendGroup]
    recent_dimensions: list[RecentDimension]
    interview_count: int
    completed_count: int
    practiced_minutes: int


class RetryInput(BaseModel):
    model_config_id: str | None = None


class FeedbackInput(BaseModel):
    target_type: Literal["report", "question"] = "report"
    target_id: str
    rating: Literal["useful", "not_useful"]
    comment: str = Field(default="", max_length=500)


class ReportSnapshotOutput(BaseModel):
    revision: int
    created_at: str
    evidence_versions: dict[str, int]
    report: ReportOutput


class ReportSnapshotList(BaseModel):
    items: list[ReportSnapshotOutput]
    next_cursor: int | None = None
