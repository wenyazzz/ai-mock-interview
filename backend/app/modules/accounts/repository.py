from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import token_hash, utcnow
from app.modules.accounts.models import AuthSession, DataExport, User


def add_session(db: AsyncSession, session: AuthSession):
    return db.add(session)


async def count_users(db: AsyncSession) -> int | None:
    return await db.scalar(select(func.count(User.id)))


def add_user(db: AsyncSession, user: User):
    return db.add(user)


async def find_user_for_login(db: AsyncSession, username: str) -> User | None:
    return await db.scalar(select(User).where(User.username == username).with_for_update())


async def find_session_for_refresh(db: AsyncSession, token: str) -> AuthSession | None:
    return await db.scalar(
        select(AuthSession)
        .where(AuthSession.refresh_token_hash == token_hash(token))
        .with_for_update()
    )


async def get_session(db: AsyncSession, identifier: str) -> AuthSession | None:
    return await db.get(AuthSession, identifier)


async def revoke_user_sessions(db: AsyncSession, user_id: str):
    return await db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


async def get_user(db: AsyncSession, user_id: str) -> User | None:
    return await db.get(User, user_id)


async def revoke_refresh_token(db: AsyncSession, refresh: str):
    return await db.execute(
        update(AuthSession)
        .where(AuthSession.refresh_token_hash == token_hash(refresh))
        .values(revoked_at=utcnow())
    )


async def revoke_other_sessions(db: AsyncSession, session_id: str, user_id: str):
    return await db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.id != session_id)
        .values(revoked_at=utcnow())
    )


async def count_active_admins(db: AsyncSession) -> int | None:
    return await db.scalar(
        select(func.count(User.id)).where(User.role == "admin", User.status == "active")
    )


async def delete_user(db: AsyncSession, user: User):
    return await db.delete(user)


async def find_active_export(db: AsyncSession, user_id: str) -> DataExport | None:
    return await db.scalar(
        select(DataExport)
        .where(DataExport.user_id == user_id, DataExport.status.in_(["pending", "generating"]))
        .limit(1)
    )


def add_export(db: AsyncSession, row: DataExport):
    return db.add(row)


async def latest_export(db: AsyncSession, user_id: str) -> DataExport | None:
    return await db.scalar(
        select(DataExport)
        .where(DataExport.user_id == user_id)
        .order_by(DataExport.created_at.desc())
        .limit(1)
    )


async def find_owned_export(db: AsyncSession, export_id: str, user_id: str) -> DataExport | None:
    return await db.scalar(
        select(DataExport).where(DataExport.id == export_id, DataExport.user_id == user_id)
    )


async def lock_user(db: AsyncSession, user_id: str) -> User | None:
    return await db.scalar(select(User).where(User.id == user_id).with_for_update())


async def list_user_exports(db: AsyncSession, user_id: str):
    return await db.scalars(select(DataExport).where(DataExport.user_id == user_id))


async def delete_user_exports(db: AsyncSession, user_id: str):
    return await db.execute(delete(DataExport).where(DataExport.user_id == user_id))


async def get_export_task(db: AsyncSession, identifier: str) -> DataExport | None:
    return await db.get(DataExport, identifier)


async def complete_export(db: AsyncSession, file_key: str, identifier: str):
    return await db.execute(
        update(DataExport)
        .where(DataExport.id == identifier, DataExport.status == "generating")
        .values(status="ready", file_key=file_key, expires_at=utcnow() + timedelta(hours=24))
    )


async def list_expired_exports(db: AsyncSession):
    return await db.scalars(
        select(DataExport).where(DataExport.expires_at < utcnow(), DataExport.file_key.is_not(None))
    )


async def fail_export_task(db: AsyncSession, identifier: str):
    await db.execute(
        update(DataExport)
        .where(DataExport.id == identifier, DataExport.status.in_(["pending", "generating"]))
        .values(status="failed")
    )


async def refresh_user(db: AsyncSession, user: User):
    await db.refresh(user)


async def find_user_by_username(db: AsyncSession, username: str) -> User | None:
    return await db.scalar(select(User).where(User.username == username))


async def revoke_all_sessions(db: AsyncSession, user_id: str) -> None:
    await db.execute(
        update(AuthSession).where(AuthSession.user_id == user_id).values(revoked_at=utcnow())
    )


async def active_admin_ids(db: AsyncSession) -> list[str]:
    return list(
        await db.scalars(select(User.id).where(User.status == "active", User.role == "admin"))
    )
