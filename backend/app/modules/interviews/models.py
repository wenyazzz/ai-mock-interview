from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import JSON_TYPE, Base
from app.core.security import utcnow, uuid7


class Interview(Base):
    __tablename__ = "interviews"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid7)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    resume_id: Mapped[str | None] = mapped_column(ForeignKey("resumes.id", ondelete="SET NULL"))
    job_target_id: Mapped[str | None] = mapped_column(
        ForeignKey("job_targets.id", ondelete="SET NULL")
    )
    recruitment_stage: Mapped[str] = mapped_column(String(16), default="campus")
    type: Mapped[str] = mapped_column(String(16), default="general")
    duration_min: Mapped[int] = mapped_column(Integer, default=30)
    difficulty: Mapped[str] = mapped_column(String(16), default="junior")
    persona: Mapped[str] = mapped_column(String(16), default="standard")
    voice: Mapped[str] = mapped_column(String(32), default="default")
    answer_mode: Mapped[str] = mapped_column(String(16), default="voice")
    status: Mapped[str] = mapped_column(String(16), default="preparing")
    resource_version: Mapped[int] = mapped_column(Integer, default=1)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    model_routes_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    assessment_plan: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    outline: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    engine_checkpoint: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    prompt_versions: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    usage: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(String(32))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index("ix_interviews_user_created", "user_id", "created_at"),
        Index(
            "uq_interviews_active_user",
            "user_id",
            unique=True,
            postgresql_where=text(
                "status IN ('preparing', 'ready', 'in_progress') AND deleted_at IS NULL"
            ),
        ),
    )


class InterviewTurn(Base):
    if TYPE_CHECKING:
        # Transient read views supplied by services.evidence, never database columns.
        original_content: str
        revision: int
        evidence_version_required: bool

    __tablename__ = "interview_turns"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid7)
    interview_id: Mapped[str] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    topic_id: Mapped[str | None] = mapped_column(String(100))
    question_turn_id: Mapped[str | None] = mapped_column(String(36))
    attempt_id: Mapped[str | None] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(32), default="question")
    content: Mapped[str] = mapped_column(Text, default="")
    input_mode: Mapped[str | None] = mapped_column(String(16))
    source: Mapped[str | None] = mapped_column(String(32))
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False)
    supersedes_turn_id: Mapped[str | None] = mapped_column(String(36))
    audio_key: Mapped[str | None] = mapped_column(String(256))
    audio_ms: Mapped[int | None] = mapped_column(Integer)
    asr_meta: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE)
    judge: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        UniqueConstraint("interview_id", "seq"),
        UniqueConstraint("interview_id", "attempt_id"),
    )


class AnswerAttempt(Base):
    __tablename__ = "answer_attempts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    interview_id: Mapped[str] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), index=True
    )
    question_turn_id: Mapped[str] = mapped_column(String(36))
    session_version: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="active")
    candidate_turn_id: Mapped[str | None] = mapped_column(String(36))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AnswerRevision(Base):
    """Append-only user corrections; the submitted turn and attempt hash stay intact."""

    __tablename__ = "answer_revisions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid7)
    turn_id: Mapped[str] = mapped_column(
        ForeignKey("interview_turns.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    base_revision: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(500), default="")
    source: Mapped[str] = mapped_column(String(32), default="user_correction")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("turn_id", "revision"),)


class TaskSubmission(Base):
    """Candidate work is stored separately from the task's immutable source material."""

    __tablename__ = "task_submissions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid7)
    interview_id: Mapped[str] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), index=True
    )
    topic_id: Mapped[str] = mapped_column(String(100))
    client_submission_id: Mapped[str] = mapped_column(String(100))
    candidate_turn_id: Mapped[str | None] = mapped_column(
        ForeignKey("interview_turns.id", ondelete="SET NULL")
    )
    material_revision: Mapped[str] = mapped_column(String(100))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    code: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    verification_plan: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        UniqueConstraint("interview_id", "client_submission_id"),
        UniqueConstraint("interview_id", "topic_id", "revision"),
    )


class TelemetryEvent(Base):
    """Bounded timing metadata only; content, credentials and audio are never recorded."""

    __tablename__ = "telemetry_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid7)
    interview_id: Mapped[str] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[str] = mapped_column(String(100))
    stage: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    clock_source: Mapped[str] = mapped_column(String(16))
    response_kind: Mapped[str] = mapped_column(String(32), default="normal_question")
    page_session_id: Mapped[str | None] = mapped_column(String(100))
    client_monotonic_ms: Mapped[float | None] = mapped_column(Float)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    attempt_id: Mapped[str | None] = mapped_column(String(100))
    question_turn_id: Mapped[str | None] = mapped_column(String(100))
    response_turn_id: Mapped[str | None] = mapped_column(String(100))
    generation_id: Mapped[str | None] = mapped_column(String(100))
    playback_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("interview_id", "event_id"),)
