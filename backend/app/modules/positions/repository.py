from collections.abc import Sequence

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.positions.models import JobTarget, Position


async def get_position(db: AsyncSession, identifier: str) -> Position | None:
    return await db.get(Position, identifier)


def add_builtin_position(
    db: AsyncSession,
    category: str | None,
    description: str,
    identifier: str,
    index: int,
    jd: str,
    name: str,
    skills: list[str],
):
    return db.add(
        Position(
            id=identifier,
            category=category,
            name=name,
            description=description,
            skills=skills,
            default_jd=jd,
            builtin=True,
            sort=index,
        )
    )


def add_position(db: AsyncSession, row: Position):
    return db.add(row)


def add_target(db: AsyncSession, row: JobTarget):
    return db.add(row)


async def get_target(db: AsyncSession, target_id: str, user_id: str) -> JobTarget | None:
    return await db.scalar(
        select(JobTarget).where(JobTarget.id == target_id, JobTarget.user_id == user_id)
    )


async def list_positions(
    db: AsyncSession, category: str | None, q: str | None, include_disabled: bool
) -> Sequence[Position]:
    statement = select(Position)
    if not include_disabled:
        statement = statement.where(Position.enabled.is_(True))
    if category and category != "全部":
        statement = statement.where(Position.category == category)
    if q:
        statement = statement.where(
            or_(Position.name.ilike(f"%{q[:100]}%"), Position.description.ilike(f"%{q[:100]}%"))
        )
    return (await db.scalars(statement.order_by(Position.sort, Position.id))).all()


async def delete_targets(db: AsyncSession, user_id: str):
    await db.execute(delete(JobTarget).where(JobTarget.user_id == user_id))
