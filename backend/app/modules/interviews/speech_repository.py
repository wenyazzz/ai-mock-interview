"""Interview reads for realtime speech ownership and attempt validation."""

from sqlalchemy.ext.asyncio import AsyncSession

from .models import Interview


async def get_interview(db: AsyncSession, iid: str) -> Interview | None:
    return await db.get(Interview, iid)
