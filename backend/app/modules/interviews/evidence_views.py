"""Read effective evidence without mutating original submitted answers."""

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from . import repository
from .models import InterviewTurn


async def effective_turns(db: AsyncSession, turns: Sequence[InterviewTurn]) -> list[InterviewTurn]:
    """Return transient views; assigning effective text must never mutate ORM originals."""
    ids = [turn.id for turn in turns if turn.role == "candidate"]
    revisions = (await repository.revisions_for_turns(db, ids)).all() if ids else []
    latest = {revision.turn_id: revision for revision in revisions}
    result = []
    for turn in turns:
        view = InterviewTurn(
            **{column.key: getattr(turn, column.key) for column in InterviewTurn.__table__.columns}
        )
        revision = latest.get(turn.id)
        view.original_content = turn.content
        view.revision = revision.revision if revision else 1
        view.evidence_version_required = bool(revision) or bool(
            (turn.asr_meta or {}).get("evidence_version")
        )
        if revision:
            view.content = revision.content
        result.append(view)
    return result


async def evidence_versions(db: AsyncSession, iid: str) -> dict[str, int]:
    turns = (await repository.candidate_turns(db, iid)).all()
    return {turn.id: getattr(turn, "revision", 1) for turn in await effective_turns(db, turns)}
