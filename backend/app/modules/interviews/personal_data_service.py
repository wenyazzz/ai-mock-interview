"""Personal export, removal and audio-retention operations."""

from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import utcnow
from app.modules.jobs.service import cancel_for_resources

from . import repository


async def export_personal_data(
    db: AsyncSession, user_id: str, data: dict[str, Any], files: list[tuple[Path, str]]
) -> None:
    from app.modules.accounts.service import serialize_record

    records = {record["id"]: record for record in data.setdefault("interviews", [])}
    for interview in await repository.export_sessions(db, user_id):
        record = records.get(interview.id)
        if record is None:
            record = {"id": interview.id, "report": None, "report_snapshots": []}
            data["interviews"].append(record)
        record.update(
            serialize_record(
                interview,
                (
                    "id",
                    "recruitment_stage",
                    "type",
                    "duration_min",
                    "difficulty",
                    "persona",
                    "answer_mode",
                    "status",
                    "input_snapshot",
                    "assessment_plan",
                    "outline",
                    "engine_checkpoint",
                    "prompt_versions",
                    "usage",
                    "created_at",
                    "started_at",
                    "ended_at",
                    "end_reason",
                ),
            )
        )
        turns = list((await repository.ordered_turns(db, interview.id)).all())
        record["transcript"] = [
            serialize_record(
                turn,
                (
                    "id",
                    "seq",
                    "role",
                    "topic_id",
                    "question_turn_id",
                    "attempt_id",
                    "kind",
                    "content",
                    "input_mode",
                    "source",
                    "audio_ms",
                    "interrupted",
                    "supersedes_turn_id",
                    "created_at",
                ),
            )
            for turn in turns
        ]
        revisions = list(
            (await repository.revisions_for_turns(db, [turn.id for turn in turns])).all()
        )
        record["answer_revisions"] = [
            serialize_record(
                revision,
                (
                    "id",
                    "turn_id",
                    "revision",
                    "base_revision",
                    "content",
                    "reason",
                    "source",
                    "created_at",
                ),
            )
            for revision in revisions
        ]
        submissions = await repository.export_submissions(db, interview.id)
        record["task_submissions"] = [
            serialize_record(
                submission,
                (
                    "id",
                    "topic_id",
                    "client_submission_id",
                    "candidate_turn_id",
                    "material_revision",
                    "revision",
                    "code",
                    "explanation",
                    "verification_plan",
                    "created_at",
                ),
            )
            for submission in submissions
        ]
        timings = await repository.export_telemetry(db, interview.id)
        record["timing_events"] = [
            serialize_record(
                event,
                (
                    "event_id",
                    "stage",
                    "status",
                    "clock_source",
                    "response_kind",
                    "page_session_id",
                    "client_monotonic_ms",
                    "duration_ms",
                    "attempt_id",
                    "question_turn_id",
                    "response_turn_id",
                    "generation_id",
                    "playback_id",
                    "created_at",
                ),
            )
            for event in timings
        ]
        for turn in turns:
            if turn.audio_key:
                path = settings.data_dir / turn.audio_key
                files.append((path, f"recordings/{interview.id}/{turn.id}{path.suffix}"))


async def clear_personal_data(db: AsyncSession, user_id: str) -> list[Path]:
    records = await repository.lock_personal_sessions(db, user_id)
    identifiers = [record.id for record in records]
    audio_keys = await repository.audio_keys_for_sessions(db, identifiers) if identifiers else []
    if identifiers:
        await cancel_for_resources(db, identifiers)
    await repository.delete_personal_sessions(db, user_id)
    return [settings.data_dir / key for key in audio_keys]


async def cleanup_expired_audio(db: AsyncSession) -> None:
    for turn in await repository.expired_audio(
        db, utcnow() - timedelta(days=settings.audio_retention_days)
    ):
        (settings.data_dir / (turn.audio_key or "")).unlink(missing_ok=True)
        turn.audio_key = None
