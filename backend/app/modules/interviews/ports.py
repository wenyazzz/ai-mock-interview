"""Report lifecycle calls bound explicitly by application composition."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from .models import Interview


class ReportView(Protocol):
    id: str
    interview_id: str
    status: str
    report_scope: str | None
    overall_score: int | None
    grade: str | None
    next_steps: list[dict[str, Any]]


@dataclass(frozen=True)
class ReportLifecycle:
    by_interview: Callable[[AsyncSession, str], Awaitable[ReportView | None]]
    by_id: Callable[[AsyncSession, str], Awaitable[ReportView | None]]
    ensure: Callable[[AsyncSession, Interview], Awaitable[None]]
    invalidate: Callable[[AsyncSession, Interview], Awaitable[bool]]


_reports: ReportLifecycle | None = None


def register_report_lifecycle(lifecycle: ReportLifecycle) -> None:
    global _reports
    _reports = lifecycle


def report_lifecycle() -> ReportLifecycle:
    if _reports is None:
        raise RuntimeError("Report lifecycle was not configured by the application")
    return _reports
