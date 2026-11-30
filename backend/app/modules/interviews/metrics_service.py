"""Validate and persist interview timing events."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.principals import Actor as User
from app.core.security import utcnow, uuid7

from . import repository
from .access_service import owned
from .domain.metrics import summarize_events
from .models import TelemetryEvent
from .runtime import locks as _locks
from .schemas import EventBatch, EventInput, EventReceipt, ResponseKind, Stage, Status

MAX_EVENTS = 3000


async def record_event(
    db: AsyncSession,
    iid: str,
    stage: Stage,
    *,
    status: Status = "success",
    duration_ms: float | None = None,
    attempt_id: str | None = None,
    question_turn_id: str | None = None,
    response_turn_id: str | None = None,
    generation_id: str | None = None,
    playback_id: str | None = None,
    event_id: str | None = None,
    response_kind: ResponseKind = "normal_question",
) -> TelemetryEvent:
    """Add a server event to the caller's transaction; do not commit interview state here."""
    identifier = event_id or uuid7()
    values = EventInput(
        event_id=identifier,
        stage=stage,
        status=status,
        response_kind=response_kind,
        page_session_id="server",
        client_monotonic_ms=0,
        duration_ms=duration_ms,
        attempt_id=attempt_id,
        question_turn_id=question_turn_id,
        response_turn_id=response_turn_id,
        generation_id=generation_id,
        playback_id=playback_id,
    ).model_dump(exclude={"page_session_id", "client_monotonic_ms"})
    existing = await repository.telemetry_event(db, iid, identifier) if event_id else None
    if existing:
        return existing
    event = TelemetryEvent(id=uuid7(), interview_id=iid, clock_source="server", **values)
    repository.add_telemetry(db, event)
    return event


async def session_metrics(db: AsyncSession, iid: str) -> dict[str, Any]:
    events = (await repository.telemetry_events(db, iid)).all()
    return summarize_events(events)


async def collect_events(iid: str, body: EventBatch, db: AsyncSession, user: User):
    async with _locks[iid]:
        await owned(db, iid, user.id)
        count = int(await repository.telemetry_count(db, iid) or 0)
        existing = {
            event.event_id: event
            for event in (
                await repository.telemetry_for_ids(
                    db, iid, [event.event_id for event in body.events]
                )
            ).all()
        }
        attempt_ids = {event.attempt_id for event in body.events if event.attempt_id}
        known_attempts = (
            set((await repository.known_attempt_ids(db, iid, attempt_ids)).all())
            if attempt_ids
            else set()
        )
        turn_ids = {
            identifier
            for event in body.events
            for identifier in (event.question_turn_id, event.response_turn_id)
            if identifier
        }
        known_turns = (
            set((await repository.known_turn_ids(db, iid, turn_ids)).all()) if turn_ids else set()
        )
        accepted = duplicates = dropped = 0
        for event in body.events:
            values = event.model_dump()
            prior = existing.get(event.event_id)
            if prior:
                if prior.clock_source != "browser" or any(
                    (getattr(prior, key) != value for key, value in values.items())
                ):
                    raise AppError(409, "TELEMETRY_CONFLICT", "同一计时标识已保存不同数据")
                duplicates += 1
                continue
            if (
                event.attempt_id
                and event.attempt_id not in known_attempts
                or any(
                    identifier not in known_turns
                    for identifier in (event.question_turn_id, event.response_turn_id)
                    if identifier
                )
            ):
                raise AppError(
                    422, "TELEMETRY_REFERENCE_INVALID", "计时事件必须关联本场已有的作答和问题"
                )
            if count + accepted >= MAX_EVENTS:
                dropped += 1
                continue
            row = TelemetryEvent(
                id=uuid7(), interview_id=iid, clock_source="browser", created_at=utcnow(), **values
            )
            repository.add_telemetry(db, row)
            existing[event.event_id] = row
            accepted += 1
        await db.commit()
    return EventReceipt(accepted=accepted, duplicates=duplicates, dropped=dropped)


async def get_metrics(iid: str, db: AsyncSession, user: User):
    await owned(db, iid, user.id)
    return await session_metrics(db, iid)
