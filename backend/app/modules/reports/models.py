from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import JSON_TYPE, Base
from app.core.security import utcnow, uuid7


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid7)
    interview_id: Mapped[str] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(16), default="generating")
    report_scope: Mapped[str | None] = mapped_column(String(16))
    overall_score: Mapped[int | None] = mapped_column(Integer)
    grade: Mapped[str | None] = mapped_column(String(1))
    summary: Mapped[str] = mapped_column(Text, default="")
    progress: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=lambda: {"done": 0, "total": 1}
    )
    coverage: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    dimensions: Mapped[list[Any]] = mapped_column(JSON_TYPE, default=list)
    strengths: Mapped[list[Any]] = mapped_column(JSON_TYPE, default=list)
    improvements: Mapped[list[Any]] = mapped_column(JSON_TYPE, default=list)
    question_reviews: Mapped[list[Any]] = mapped_column(JSON_TYPE, default=list)
    speech_metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE)
    next_steps: Mapped[list[Any]] = mapped_column(JSON_TYPE, default=list)
    rubric_version: Mapped[str] = mapped_column(String(100), default="rubric_v2")
    evaluator_version: Mapped[str] = mapped_column(String(200), default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReportSnapshot(Base):
    __tablename__ = "report_snapshots"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid7)
    report_id: Mapped[str] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    evidence_versions: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("report_id", "revision"),)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid7)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(36))
    rating: Mapped[str] = mapped_column(String(16))
    comment: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

