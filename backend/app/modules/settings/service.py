"""Shared deployment settings; transaction ownership stays with the caller."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from . import repository


async def get_setting(db: AsyncSession, key: str, default: Any = None) -> Any:
    row = await repository.get(db, key)
    return row.value if row else default


async def put_setting(db: AsyncSession, key: str, value: dict) -> None:
    await repository.put(db, key, value)
