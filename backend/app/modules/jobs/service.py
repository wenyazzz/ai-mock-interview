"""Durable job scheduling with explicitly registered business handlers."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session
from app.core.security import utcnow

from . import repository
from .models import BackgroundJob

logger = logging.getLogger(__name__)

Validate = Callable[[AsyncSession, str, int], Awaitable[bool]]
Execute = Callable[[str, int, dict[str, Any]], Awaitable[None]]
Fail = Callable[[AsyncSession, str, int], Awaitable[None]]
Outcome = Callable[[AsyncSession, str, int], Awaitable[tuple[str, str | None]]]


@dataclass(frozen=True)
class JobHandler:
    validate: Validate
    execute: Execute
    fail: Fail
    outcome: Outcome | None = None


_handlers: dict[str, JobHandler] = {}
_periodic: dict[str, Callable[[], Awaitable[None]]] = {}
_dispatcher: Callable[[str], Awaitable[None]] | None = None


def register_handler(
    kind: str, *, validate: Validate, execute: Execute, fail: Fail, outcome: Outcome | None = None
) -> None:
    _handlers[kind] = JobHandler(validate, execute, fail, outcome)


def register_periodic(name: str, callback: Callable[[], Awaitable[None]]) -> None:
    _periodic[name] = callback


def register_dispatcher(callback: Callable[[str], Awaitable[None]]) -> None:
    global _dispatcher
    _dispatcher = callback


async def enqueue(
    db: AsyncSession, kind: str, resource_id: str, resource_version: int = 1
) -> BackgroundJob:
    existing = await repository.active(db, kind, resource_id, resource_version)
    if existing:
        return existing
    resource_type = {
        "outline": "interview",
        "report": "report",
        "resume_parse": "resume",
        "export": "export",
        "knowledge_generate": "knowledge_generation",
    }[kind]
    return await repository.create(
        db,
        resource_type=resource_type,
        resource_id=resource_id,
        kind=kind,
        expected_resource_version=resource_version,
        attempt=resource_version,
    )


async def cancel_for_resources(
    db: AsyncSession, resource_ids: list[str], *, kind: str | None = None, clear_lease: bool = False
) -> None:
    await repository.cancel_for_resources(db, resource_ids, kind=kind, clear_lease=clear_lease)


async def set_payload(db: AsyncSession, job_id: str, payload: dict) -> None:
    await repository.set_payload(db, job_id, payload)


async def _valid_resource(db: AsyncSession, job: BackgroundJob) -> bool:
    handler = _handlers.get(job.kind)
    return bool(
        handler and await handler.validate(db, job.resource_id, job.expected_resource_version)
    )


async def run_job(job_id: str):
    async with async_session() as db:
        if not await repository.claim(
            db, job_id, utcnow() + timedelta(seconds=settings.job_lease_seconds)
        ):
            await db.rollback()
            return
        row = await repository.get(db, job_id)
        assert row is not None
        if not await _valid_resource(db, row):
            await repository.cancel_claim(db, job_id)
            await db.commit()
            return
        identifier, kind, version, payload, claim_attempt = (
            row.resource_id,
            row.kind,
            row.expected_resource_version,
            row.payload_ref or {},
            row.attempt,
        )
        handler = _handlers[kind]
        await db.commit()
    logger.info("background_job_started", extra={"job_id": job_id, "kind": kind})
    heartbeat = asyncio.create_task(renew_lease(job_id, claim_attempt))
    try:
        await handler.execute(identifier, version, payload)
        async with async_session() as db:
            result_status, result_error = (
                (await handler.outcome(db, identifier, version))
                if handler.outcome
                else ("succeeded", None)
            )
            await repository.transition(
                db,
                job_id,
                claim_attempt,
                version=version,
                status=result_status,
                lease_until=None,
                error=result_error,
            )
            await db.commit()
        logger.info("background_job_finished", extra={"job_id": job_id, "kind": kind})
    except asyncio.CancelledError:
        async with async_session() as db:
            await repository.transition(
                db, job_id, claim_attempt, status="pending", lease_until=None
            )
            await db.commit()
        raise
    except Exception:
        logger.error("background_job_failed", extra={"job_id": job_id, "kind": kind})
        async with async_session() as db:
            if not await repository.locked_owner(db, job_id, claim_attempt):
                return
            await handler.fail(db, identifier, version)
            await repository.transition(
                db,
                job_id,
                claim_attempt,
                version=version,
                status="failed",
                lease_until=None,
                error="后台任务失败，请检查模型设置后重试",
            )
            await db.commit()
    finally:
        heartbeat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat


async def renew_lease(job_id: str, claim_attempt: int):
    interval = max(0.02, min(30.0, settings.job_lease_seconds / 3))
    while True:
        await asyncio.sleep(interval)
        try:
            async with async_session() as db:
                changed = await repository.transition(
                    db,
                    job_id,
                    claim_attempt,
                    lease_until=utcnow() + timedelta(seconds=settings.job_lease_seconds),
                )
                await db.commit()
                if changed != 1:
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.error("job_lease_renewal_failed", extra={"job_id": job_id})


async def dispatch_pending():
    if settings.task_backend == "disabled":
        return
    async with async_session() as db:
        ids = await repository.pending_ids(db)
    if ids and _dispatcher is None:
        raise RuntimeError("Celery dispatcher has not been configured")
    for identifier in ids:
        assert _dispatcher is not None
        await _dispatcher(identifier)


async def run_periodic(name: str | None = None):
    for key, callback in _periodic.items():
        if name is None or key == name:
            await callback()


async def periodic_dispatch():
    while True:
        try:
            await dispatch_pending()
            await run_periodic()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.error("job_dispatch_failed")
        await asyncio.sleep(15)
