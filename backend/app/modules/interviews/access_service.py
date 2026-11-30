"""Ownership checks shared by interview application services."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError

from . import repository
from .models import Interview


async def owned(db: AsyncSession, iid: str, user_id: str) -> Interview:
    interview = await repository.owned_interview(db, iid, user_id)
    if not interview:
        raise AppError(404, "NOT_FOUND", "没有找到这场面试")
    return interview
