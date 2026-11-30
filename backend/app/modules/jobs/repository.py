"""Queries and state writes for durable jobs."""

from datetime import datetime
from typing import Any, cast

from sqlalchemy import or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utcnow

from .models import BackgroundJob


async def active(db: AsyncSession, kind: str, resource_id: str, version: int):
    return await db.scalar(
        select(BackgroundJob)
        .where(
            BackgroundJob.resource_id == resource_id,
            BackgroundJob.kind == kind,
            BackgroundJob.expected_resource_version == version,
            BackgroundJob.status.in_(["pending", "running"]),
        )
        .limit(1)
    )


async def create(db: AsyncSession, **values: Any) -> BackgroundJob:
    row = BackgroundJob(**values)
    db.add(row)
    await db.flush()
    return row


async def get(db: AsyncSession, identifier: str) -> BackgroundJob | None:
    return await db.get(BackgroundJob, identifier)


async def claim(db: AsyncSession, identifier: str, lease_until: datetime) -> bool:
    result = await db.execute(
        update(BackgroundJob)
        .where(
            BackgroundJob.id == identifier,
            or_(
                BackgroundJob.status == "pending",
                (BackgroundJob.status == "running") & (BackgroundJob.lease_until < utcnow()),
            ),
        )
        .values(status="running", attempt=BackgroundJob.attempt + 1, lease_until=lease_until)
    )
    return cast(CursorResult, result).rowcount == 1


async def transition(
    db: AsyncSession, identifier: str, attempt: int, *, version: int | None = None, **values: Any
) -> int:
    query = update(BackgroundJob).where(
        BackgroundJob.id == identifier,
        BackgroundJob.status == "running",
        BackgroundJob.attempt == attempt,
    )
    if version is not None:
        query = query.where(BackgroundJob.expected_resource_version == version)
    result = await db.execute(query.values(**values))
    return cast(CursorResult, result).rowcount


async def locked_owner(db: AsyncSession, identifier: str, attempt: int):
    return await db.scalar(
        select(BackgroundJob)
        .where(
            BackgroundJob.id == identifier,
            BackgroundJob.status == "running",
            BackgroundJob.attempt == attempt,
        )
        .with_for_update()
    )


async def cancel_claim(db: AsyncSession, identifier: str) -> None:
    await db.execute(
        update(BackgroundJob).where(BackgroundJob.id == identifier).values(status="cancelled")
    )


async def pending_ids(db: AsyncSession) -> list[str]:
    return list(
        (
            await db.scalars(
                select(BackgroundJob.id)
                .where(
                    or_(
                        BackgroundJob.status == "pending",
                        (BackgroundJob.status == "running")
                        & (BackgroundJob.lease_until < utcnow()),
                    )
                )
                .order_by(BackgroundJob.created_at)
                .limit(100)
            )
        ).all()
    )


async def cancel_for_resources(
    db: AsyncSession, resource_ids: list[str], *, kind: str | None = None, clear_lease: bool = False
) -> None:
    if not resource_ids:
        return
    query = update(BackgroundJob).where(
        BackgroundJob.resource_id.in_(resource_ids),
        BackgroundJob.status.in_(["pending", "running"]),
    )
    if kind is not None:
        query = query.where(BackgroundJob.kind == kind)
    values: dict[str, Any] = {"status": "cancelled"}
    if clear_lease:
        values["lease_until"] = None
    await db.execute(query.values(**values))


async def set_payload(db: AsyncSession, identifier: str, payload: dict) -> None:
    await db.execute(
        update(BackgroundJob).where(BackgroundJob.id == identifier).values(payload_ref=payload)
    )
