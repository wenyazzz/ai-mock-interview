from __future__ import annotations

from typing import Any

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.interviews.models import (
    Interview,
)

from .models import Feedback, Report, ReportSnapshot

ACTIVE = ("preparing", "ready", "in_progress")
TERMINAL = ("completed", "abandoned", "cancelled", "expired", "failed")


async def by_id(db: AsyncSession, report_id: str) -> Report | None:
    return await db.get(Report, report_id)


async def snapshots_page(db: AsyncSession, report_id: str, before: int | None, limit: int):
    query = select(ReportSnapshot).where(ReportSnapshot.report_id == report_id)
    if before:
        query = query.where(ReportSnapshot.revision < before)
    return (await db.scalars(query.order_by(ReportSnapshot.revision.desc()).limit(limit + 1))).all()


async def lock_generation(db: AsyncSession, report_id: str, revision: int) -> bool:
    return (
        await db.scalar(
            select(Report.id)
            .where(
                Report.id == report_id, Report.revision == revision, Report.status == "generating"
            )
            .with_for_update()
        )
        is not None
    )


async def save_completed(
    db: AsyncSession,
    report_id: str,
    revision: int,
    iid: str,
    resource_version: int,
    values: dict[str, Any],
):
    active_interview = exists(
        select(Interview.id).where(
            Interview.id == iid,
            Interview.resource_version == resource_version,
            Interview.deleted_at.is_(None),
            Interview.status.in_(("completed", "abandoned")),
        )
    )
    return await db.execute(
        update(Report)
        .where(
            Report.id == report_id,
            Report.revision == revision,
            Report.status == "generating",
            active_interview,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )


async def save_failed(
    db: AsyncSession, iid: str, revision: int, resource_version: int, error: dict[str, Any]
):
    active_interview = exists(
        select(Interview.id).where(
            Interview.id == iid,
            Interview.resource_version == resource_version,
            Interview.deleted_at.is_(None),
        )
    )
    return await db.execute(
        update(Report)
        .where(
            Report.interview_id == iid,
            Report.revision == revision,
            Report.status == "generating",
            active_interview,
        )
        .values(status="failed", error=error)
        .execution_options(synchronize_session=False)
    )


def add_snapshot(db: AsyncSession, snapshot: ReportSnapshot) -> None:
    db.add(snapshot)


async def fail_report_job(db: AsyncSession, iid: str, revision: int) -> None:
    await db.execute(
        update(Report)
        .where(
            Report.interview_id == iid,
            Report.revision == revision,
            Report.status == "generating",
            exists(select(Interview.id).where(Interview.id == iid, Interview.deleted_at.is_(None))),
        )
        .values(
            status="failed",
            error={
                "code": "JOB_FAILED",
                "message": "报告生成失败，已保存完整对话，可以检查模型设置后重试",
            },
        )
    )


async def by_interview(db: AsyncSession, iid: str) -> Report | None:
    return await db.scalar(select(Report).where(Report.interview_id == iid))


async def snapshot_exists(db: AsyncSession, report_id: str, revision: int) -> str | None:
    return await db.scalar(
        select(ReportSnapshot.id).where(
            ReportSnapshot.report_id == report_id, ReportSnapshot.revision == revision
        )
    )


async def latest_snapshot(db: AsyncSession, report_id: str) -> ReportSnapshot | None:
    return await db.scalar(
        select(ReportSnapshot)
        .where(ReportSnapshot.report_id == report_id)
        .order_by(ReportSnapshot.revision.desc())
        .limit(1)
    )


async def set_progress(
    db: AsyncSession, report_id: str, revision: int, done: int, total: int
) -> None:
    await db.execute(
        update(Report)
        .where(Report.id == report_id, Report.revision == revision, Report.status == "generating")
        .values(progress={"done": done, "total": total})
        .execution_options(synchronize_session=False)
    )


async def refresh_report(db: AsyncSession, report: Report) -> None:
    await db.refresh(report)


def add_report(db: AsyncSession, report: Report) -> None:
    db.add(report)


def add_feedback(db: AsyncSession, feedback: Feedback) -> None:
    db.add(feedback)


async def export_reports(db: AsyncSession, user_id: str):
    return list(
        (
            await db.scalars(
                select(Report)
                .join(Interview, Interview.id == Report.interview_id)
                .where(Interview.user_id == user_id, Interview.deleted_at.is_(None))
            )
        ).all()
    )


async def export_snapshots(db: AsyncSession, report_id: str):
    return list(
        (
            await db.scalars(
                select(ReportSnapshot)
                .where(ReportSnapshot.report_id == report_id)
                .order_by(ReportSnapshot.revision)
            )
        ).all()
    )


async def export_feedback(db: AsyncSession, user_id: str):
    return list((await db.scalars(select(Feedback).where(Feedback.user_id == user_id))).all())


async def delete_personal_reports(db: AsyncSession, user_id: str) -> None:
    ids = select(Interview.id).where(Interview.user_id == user_id)
    await db.execute(delete(Report).where(Report.interview_id.in_(ids)))
    await db.execute(delete(Feedback).where(Feedback.user_id == user_id))
