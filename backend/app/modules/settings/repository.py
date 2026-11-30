"""Persistence for deployment-scoped key/value settings."""

from sqlalchemy.ext.asyncio import AsyncSession

from .models import AppSetting


async def get(db: AsyncSession, key: str) -> AppSetting | None:
    return await db.get(AppSetting, key)


async def put(db: AsyncSession, key: str, value: dict) -> None:
    row = await get(db, key)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
