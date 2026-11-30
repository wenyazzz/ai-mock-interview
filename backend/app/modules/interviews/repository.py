from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    AnswerAttempt,
    AnswerRevision,
    Interview,
    InterviewTurn,
    TaskSubmission,
    TelemetryEvent,
)

ACTIVE = ("preparing", "ready", "in_progress")


async def list_interviews(
    db: AsyncSession,
    user_id: str,
    cursor: str | None,
    limit: int,
    kind: str | None,
    position_id: str | None,
    status: str | None,
):
    query = select(Interview).where(Interview.user_id == user_id, Interview.deleted_at.is_(None))
    if kind:
        query = query.where(Interview.type == kind)
    if status:
        query = query.where(Interview.status == status)
    if position_id:
        query = query.where(Interview.input_snapshot["position_id"].as_string() == position_id)
    if cursor:
        query = query.where(Interview.id < cursor)
    return (
        await db.scalars(
            query.order_by(Interview.created_at.desc(), Interview.id.desc()).limit(
                min(max(limit, 1), 100) + 1
            )
        )
    ).all()


async def context_turns(db: AsyncSession, iid: str, through_seq: int | None):
    query = (
        select(InterviewTurn)
        .where(InterviewTurn.interview_id == iid, InterviewTurn.interrupted.is_(False))
        .order_by(InterviewTurn.seq)
    )
    if through_seq is not None:
        query = query.where(InterviewTurn.seq <= through_seq)
    return (await db.scalars(query)).all()


async def revisions_page(db: AsyncSession, turn_id: str, before: int | None, limit: int):
    query = select(AnswerRevision).where(AnswerRevision.turn_id == turn_id)
    if before:
        query = query.where(AnswerRevision.revision < before)
    return (await db.scalars(query.order_by(AnswerRevision.revision.desc()).limit(limit + 1))).all()


async def get_record(db: AsyncSession, iid: str) -> Interview | None:
    return await db.get(Interview, iid)


async def get_turn(db: AsyncSession, turn_id: str | None) -> InterviewTurn | None:
    return await db.get(InterviewTurn, turn_id)


async def history_for_user(db: AsyncSession, user_id: str):
    return (
        await db.scalars(
            select(Interview)
            .where(Interview.user_id == user_id, Interview.deleted_at.is_(None))
            .order_by(Interview.created_at.desc())
        )
    ).all()


async def submissions_for_report(db: AsyncSession, iid: str):
    return list(
        (
            await db.scalars(
                select(TaskSubmission)
                .where(TaskSubmission.interview_id == iid)
                .order_by(TaskSubmission.revision)
            )
        ).all()
    )


async def update_report_prompt_version(
    db: AsyncSession, iid: str, resource_version: int, prompt_versions: dict[str, Any]
) -> bool:
    result = await db.execute(
        update(Interview)
        .where(
            Interview.id == iid,
            Interview.resource_version == resource_version,
            Interview.deleted_at.is_(None),
            Interview.status.in_(("completed", "abandoned")),
        )
        .values(prompt_versions=prompt_versions)
        .execution_options(synchronize_session=False)
    )
    return cast(CursorResult, result).rowcount == 1


async def save_report_usage(
    db: AsyncSession, iid: str, resource_version: int, usage: dict[str, Any]
) -> None:
    await db.execute(
        update(Interview)
        .where(
            Interview.id == iid,
            Interview.resource_version == resource_version,
            Interview.deleted_at.is_(None),
        )
        .values(usage=usage)
        .execution_options(synchronize_session=False)
    )


def add_submission(db: AsyncSession, submission: TaskSubmission, turn: InterviewTurn) -> None:
    db.add_all([submission, turn])


async def fail_outline(db: AsyncSession, iid: str, version: int) -> None:
    await db.execute(
        update(Interview)
        .where(
            Interview.id == iid,
            Interview.resource_version == version,
            Interview.status == "preparing",
            Interview.deleted_at.is_(None),
        )
        .values(
            status="failed",
            error_message="面试准备失败，请检查模型设置后重新创建",
            resource_version=version + 1,
        )
    )


async def owned_interview(db: AsyncSession, iid: str, user_id: str) -> Interview | None:
    return await db.scalar(
        select(Interview).where(
            Interview.id == iid, Interview.user_id == user_id, Interview.deleted_at.is_(None)
        )
    )


async def active_for_user(db: AsyncSession, user_id: str) -> Interview | None:
    return await db.scalar(
        select(Interview).where(
            Interview.user_id == user_id,
            Interview.status.in_(ACTIVE),
            Interview.deleted_at.is_(None),
        )
    )


async def for_user(db: AsyncSession, user_id: str):
    return await db.scalars(
        select(Interview).where(Interview.user_id == user_id, Interview.deleted_at.is_(None))
    )


async def save_preparation(
    db: AsyncSession, iid: str, version: int, values: dict[str, Any]
) -> None:
    await db.execute(
        update(Interview)
        .where(
            Interview.id == iid,
            Interview.status == "preparing",
            Interview.resource_version == version,
            Interview.deleted_at.is_(None),
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )


async def ordered_turns(db: AsyncSession, iid: str):
    return await db.scalars(
        select(InterviewTurn).where(InterviewTurn.interview_id == iid).order_by(InterviewTurn.seq)
    )


async def turns(db: AsyncSession, iid: str):
    return await db.scalars(select(InterviewTurn).where(InterviewTurn.interview_id == iid))


async def last_turn_seq(db: AsyncSession, iid: str) -> int | None:
    return await db.scalar(
        select(InterviewTurn.seq)
        .where(InterviewTurn.interview_id == iid)
        .order_by(InterviewTurn.seq.desc())
        .limit(1)
    )


async def get_attempt(db: AsyncSession, attempt_id: str | None) -> AnswerAttempt | None:
    return await db.get(AnswerAttempt, attempt_id)


async def candidate_turn(db: AsyncSession, iid: str, turn_id: str) -> InterviewTurn | None:
    return await db.scalar(
        select(InterviewTurn).where(
            InterviewTurn.id == turn_id,
            InterviewTurn.interview_id == iid,
            InterviewTurn.role == "candidate",
        )
    )


async def turn_in_interview(db: AsyncSession, iid: str, turn_id: str) -> InterviewTurn | None:
    return await db.scalar(
        select(InterviewTurn).where(InterviewTurn.id == turn_id, InterviewTurn.interview_id == iid)
    )


async def active_ids(db: AsyncSession):
    return await db.scalars(
        select(Interview.id).where(Interview.status.in_(ACTIVE), Interview.deleted_at.is_(None))
    )


async def revisions_for_turns(db: AsyncSession, turn_ids: Sequence[str]):
    return await db.scalars(
        select(AnswerRevision)
        .where(AnswerRevision.turn_id.in_(turn_ids))
        .order_by(AnswerRevision.revision)
    )


async def candidate_turns(db: AsyncSession, iid: str):
    return await db.scalars(
        select(InterviewTurn).where(
            InterviewTurn.interview_id == iid, InterviewTurn.role == "candidate"
        )
    )


async def topic_turns(db: AsyncSession, iid: str, topic_id: str):
    return await db.scalars(
        select(InterviewTurn)
        .where(InterviewTurn.interview_id == iid, InterviewTurn.topic_id == topic_id)
        .order_by(InterviewTurn.seq)
    )


async def latest_revision(db: AsyncSession, turn_id: str) -> AnswerRevision | None:
    return await db.scalar(
        select(AnswerRevision)
        .where(AnswerRevision.turn_id == turn_id)
        .order_by(AnswerRevision.revision.desc())
        .limit(1)
    )


async def turn_for_attempt(db: AsyncSession, iid: str, attempt_id: str) -> InterviewTurn | None:
    return await db.scalar(
        select(InterviewTurn).where(
            InterviewTurn.interview_id == iid, InterviewTurn.attempt_id == attempt_id
        )
    )


async def first_answer(db: AsyncSession, iid: str, question_id: str) -> InterviewTurn | None:
    return await db.scalar(
        select(InterviewTurn)
        .where(
            InterviewTurn.interview_id == iid,
            InterviewTurn.question_turn_id == question_id,
            InterviewTurn.role == "candidate",
            InterviewTurn.kind == "answer",
        )
        .limit(1)
    )


async def submission_for_client(
    db: AsyncSession, iid: str, client_submission_id: str
) -> TaskSubmission | None:
    return await db.scalar(
        select(TaskSubmission).where(
            TaskSubmission.interview_id == iid,
            TaskSubmission.client_submission_id == client_submission_id,
        )
    )


async def previous_answers(db: AsyncSession, iid: str, before_seq: int):
    return await db.scalars(
        select(InterviewTurn)
        .where(
            InterviewTurn.interview_id == iid,
            InterviewTurn.role == "candidate",
            InterviewTurn.kind == "answer",
            InterviewTurn.seq < before_seq,
        )
        .order_by(InterviewTurn.seq.desc())
        .limit(8)
    )


async def telemetry_event(db: AsyncSession, iid: str, event_id: str) -> TelemetryEvent | None:
    return await db.scalar(
        select(TelemetryEvent).where(
            TelemetryEvent.interview_id == iid, TelemetryEvent.event_id == event_id
        )
    )


async def telemetry_events(db: AsyncSession, iid: str):
    return await db.scalars(
        select(TelemetryEvent)
        .where(TelemetryEvent.interview_id == iid)
        .order_by(TelemetryEvent.created_at, TelemetryEvent.id)
    )


async def telemetry_count(db: AsyncSession, iid: str) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(TelemetryEvent)
            .where(TelemetryEvent.interview_id == iid)
        )
    ) or 0


async def telemetry_for_ids(db: AsyncSession, iid: str, event_ids: Sequence[str]):
    return await db.scalars(
        select(TelemetryEvent).where(
            TelemetryEvent.interview_id == iid, TelemetryEvent.event_id.in_(event_ids)
        )
    )


async def known_attempt_ids(db: AsyncSession, iid: str, attempt_ids: set[str]):
    return await db.scalars(
        select(AnswerAttempt.id).where(
            AnswerAttempt.interview_id == iid, AnswerAttempt.id.in_(attempt_ids)
        )
    )


async def known_turn_ids(db: AsyncSession, iid: str, turn_ids: set[str]):
    return await db.scalars(
        select(InterviewTurn.id).where(
            InterviewTurn.interview_id == iid, InterviewTurn.id.in_(turn_ids)
        )
    )


async def refresh_record(db: AsyncSession, interview: Interview) -> None:
    await db.refresh(interview)


async def refresh_attempt(db: AsyncSession, attempt: AnswerAttempt) -> None:
    await db.refresh(attempt)


def add_record(db: AsyncSession, interview: Interview) -> None:
    db.add(interview)


def add_turn(db: AsyncSession, turn: InterviewTurn) -> None:
    db.add(turn)


def add_attempt(db: AsyncSession, attempt: AnswerAttempt) -> None:
    db.add(attempt)


def add_revision(db: AsyncSession, revision: AnswerRevision) -> None:
    db.add(revision)


def add_telemetry(db: AsyncSession, event: TelemetryEvent) -> None:
    db.add(event)


async def remove_record(db: AsyncSession, interview: Interview) -> None:
    await db.delete(interview)


async def export_sessions(db: AsyncSession, user_id: str):
    return list(
        (
            await db.scalars(
                select(Interview).where(
                    Interview.user_id == user_id, Interview.deleted_at.is_(None)
                )
            )
        ).all()
    )


async def export_submissions(db: AsyncSession, iid: str):
    return list(
        (
            await db.scalars(
                select(TaskSubmission)
                .where(TaskSubmission.interview_id == iid)
                .order_by(TaskSubmission.created_at)
            )
        ).all()
    )


async def export_telemetry(db: AsyncSession, iid: str):
    return list(
        (
            await db.scalars(
                select(TelemetryEvent)
                .where(TelemetryEvent.interview_id == iid)
                .order_by(TelemetryEvent.created_at)
            )
        ).all()
    )


async def lock_personal_sessions(db: AsyncSession, user_id: str):
    return list(
        (
            await db.scalars(
                select(Interview).where(Interview.user_id == user_id).with_for_update()
            )
        ).all()
    )


async def audio_keys_for_sessions(db: AsyncSession, ids: list[str]) -> list[str]:
    return [
        key
        for key in await db.scalars(
            select(InterviewTurn.audio_key).where(
                InterviewTurn.interview_id.in_(ids), InterviewTurn.audio_key.is_not(None)
            )
        )
        if key
    ]


async def delete_personal_sessions(db: AsyncSession, user_id: str) -> None:
    await db.execute(delete(Interview).where(Interview.user_id == user_id))


async def expired_audio(db: AsyncSession, before):
    return list(
        (
            await db.scalars(
                select(InterviewTurn).where(
                    InterviewTurn.created_at < before, InterviewTurn.audio_key.is_not(None)
                )
            )
        ).all()
    )


async def active_model_snapshots(db: AsyncSession):
    return list(
        (
            await db.scalars(
                select(Interview).where(
                    Interview.status.in_(ACTIVE), Interview.deleted_at.is_(None)
                )
            )
        ).all()
    )
