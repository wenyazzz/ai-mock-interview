from __future__ import annotations

import asyncio
import json
import secrets
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session
from app.core.errors import AppError
from app.core.security import (
    aware,
    decode_access,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    token_hash,
    utcnow,
    uuid7,
    verify_password,
)
from app.modules.accounts import repository
from app.modules.accounts.models import AuthSession, DataExport, User
from app.modules.accounts.schemas import (
    LoginInput,
    PasswordChange,
    PasswordConfirm,
    SetupInput,
    UserOutput,
    UserPatch,
)
from app.modules.settings.service import get_setting, put_setting

setup_lock = asyncio.Lock()
login_lock = asyncio.Lock()
refresh_lock = asyncio.Lock()


def user_output(user: User) -> dict:
    return UserOutput.model_validate(user).model_dump(mode="json")


async def create_session(db: AsyncSession, user: User, context: ClientContext, family_id=None):
    refresh = secrets.token_urlsafe(48)
    session = AuthSession(
        id=uuid7(),
        user_id=user.id,
        refresh_token_hash=token_hash(refresh),
        family_id=family_id or uuid7(),
        expires_at=utcnow() + timedelta(days=30),
        user_agent=context.user_agent[:512],
        ip=context.ip,
    )
    repository.add_session(db, session)
    return (session, refresh)


async def setup_status(*, db: AsyncSession):
    account_exists = bool(await repository.count_users(db))
    completed = await get_setting(db, "setup_completed", {"completed": False})
    return {"account_exists": account_exists, "setup_completed": bool(completed.get("completed"))}


async def setup(*, data: SetupInput, context: ClientContext, db: AsyncSession):
    async with setup_lock:
        if await repository.count_users(db):
            raise AppError(409, "SETUP_ALREADY_DONE", "账号已创建，请登录后继续初始化")
        user = User(
            id=uuid7(),
            username=data.username.lower(),
            password_hash=await asyncio.to_thread(hash_password, data.password),
            role="admin",
            nickname=data.nickname.strip(),
        )
        repository.add_user(db, user)
        await db.flush()
        await put_setting(db, "setup_admin_id", {"id": user.id})
        await put_setting(db, "setup_completed", {"completed": False})
        session, refresh = await create_session(db, user, context)
        try:
            if _setup_initializer is not None:
                await _setup_initializer(db, user.id)
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise AppError(409, "SETUP_ALREADY_DONE", "账号已创建，请登录后继续初始化") from None
        return (user, session, refresh)


async def complete_setup(*, user: User, db: AsyncSession):
    owner = await get_setting(db, "setup_admin_id", {})
    if user.role != "admin" or owner.get("id") != user.id:
        raise AppError(403, "FORBIDDEN", "只有创建首个账号的管理员可以继续初始化")
    await put_setting(db, "setup_completed", {"completed": True})
    await db.commit()
    return {"setup_completed": True}


async def login(*, data: LoginInput, context: ClientContext, db: AsyncSession):
    username = data.username.lower()
    async with login_lock:
        user = await repository.find_user_for_login(db, username)
        failure_key = "login:" + token_hash(username)
        previous = await get_setting(db, failure_key, {"count": 0})
        until = previous.get("until", 0)
        if until > utcnow().timestamp():
            raise AppError(
                423,
                "ACCOUNT_LOCKED",
                "尝试次数过多，请 15 分钟后再试",
                {"remaining_seconds": int(until - utcnow().timestamp())},
            )
        if until:
            previous = {"count": 0}
        valid = await asyncio.to_thread(
            verify_password, data.password, user.password_hash if user else None
        )
        if not valid or not user or user.status != "active":
            count = previous["count"] + 1
            locked = utcnow() + timedelta(minutes=15) if count >= 5 else None
            await put_setting(
                db, failure_key, {"count": count, "until": locked.timestamp() if locked else 0}
            )
            if user:
                user.failed_login_count = count
                user.locked_until = locked
            await db.commit()
            if locked:
                raise AppError(
                    423,
                    "ACCOUNT_LOCKED",
                    "尝试次数过多，请 15 分钟后再试",
                    {"remaining_seconds": 900},
                )
            raise AppError(401, "INVALID_CREDENTIALS", "用户名或密码不正确")
        user.failed_login_count = 0
        user.locked_until = None
        user.last_login_at = utcnow()
        await put_setting(db, failure_key, {"count": 0, "until": 0})
        session, refresh = await create_session(db, user, context)
        await db.commit()
        return (user, session, refresh)


async def register():
    raise AppError(
        403, "REGISTRATION_CLOSED", "当前部署未开放注册，邀请和多用户功能将在后续版本提供"
    )


async def refresh_login(*, context: ClientContext, db: AsyncSession):
    token = context.refresh_token
    if not token:
        raise AppError(401, "UNAUTHENTICATED", "请重新登录")
    async with refresh_lock:
        old = await repository.find_session_for_refresh(db, token)
        if not old:
            raise AppError(401, "UNAUTHENTICATED", "登录已失效，请重新登录")
        rotation_key = "refresh_rotation:" + old.id
        if old.revoked_at:
            receipt = await get_setting(db, rotation_key, {})
            received_at = context.received_at
            same_client = old.ip == context.ip and old.user_agent == context.user_agent[:512]
            if (
                same_client
                and receipt.get("completed_at", 0) >= received_at
                and (utcnow().timestamp() - receipt.get("completed_at", 0) <= 5)
            ):
                replacement = await repository.get_session(db, receipt.get("session_id"))
                if (
                    replacement
                    and replacement.user_id == old.user_id
                    and (not replacement.revoked_at)
                ):
                    return (old.user_id, replacement, decrypt_secret(receipt["refresh_token_enc"]))
            await repository.revoke_user_sessions(db, old.user_id)
            await db.commit()
            raise AppError(401, "TOKEN_REPLAY", "登录已失效，请重新登录")
        if aware(old.expires_at) <= utcnow():
            raise AppError(401, "TOKEN_EXPIRED", "登录已过期，请重新登录")
        user = await repository.get_user(db, old.user_id)
        if not user or user.status != "active":
            raise AppError(401, "UNAUTHENTICATED", "登录已失效，请重新登录")
        old.revoked_at = utcnow()
        session, token = await create_session(db, user, context, old.family_id)
        await put_setting(
            db,
            rotation_key,
            {
                "completed_at": utcnow().timestamp(),
                "session_id": session.id,
                "refresh_token_enc": encrypt_secret(token),
            },
        )
        await db.commit()
        return (user.id, session, token)


async def logout(*, context: ClientContext, db: AsyncSession):
    refresh = context.refresh_token
    if refresh:
        await repository.revoke_refresh_token(db, refresh)
        await db.commit()
    return {"ok": True}


async def me(*, user: User):
    return user


async def patch_me(*, data: UserPatch, user: User, db: AsyncSession):
    for field in ("nickname", "recruitment_stage", "target_city"):
        value = getattr(data, field)
        if value is not None:
            setattr(user, field, value)
    if data.settings:
        user.settings = {**user.settings, **data.settings.model_dump(exclude_none=True)}
    await db.commit()
    return user


async def change_password(*, data: PasswordChange, session_id: str, user: User, db: AsyncSession):
    if not await asyncio.to_thread(verify_password, data.old_password, user.password_hash):
        raise AppError(401, "INVALID_CREDENTIALS", "原密码不正确")
    user.password_hash = await asyncio.to_thread(hash_password, data.new_password)
    await repository.revoke_other_sessions(db, session_id, user.id)
    await db.commit()
    return {"ok": True}


async def _confirm(password: str, user: User):
    if not await asyncio.to_thread(verify_password, password, user.password_hash):
        raise AppError(401, "INVALID_CREDENTIALS", "密码不正确")


async def clear_personal_data(*, data: PasswordConfirm, user: User, db: AsyncSession):
    await _confirm(data.password, user)
    paths = await _clear_data(db, user.id)
    await db.commit()
    for path in paths:
        path.unlink(missing_ok=True)
    return {"ok": True}


async def delete_account(*, data: PasswordConfirm, user: User, db: AsyncSession):
    await _confirm(data.password, user)
    admins = await repository.count_active_admins(db)
    if user.role == "admin" and (admins or 0) <= 1:
        raise AppError(
            409, "LAST_ADMIN", "最后一个管理员不能删除账号。可以清空个人练习数据并保留管理账号"
        )
    paths = await _clear_data(db, user.id)
    await repository.delete_user(db, user)
    await db.commit()
    for path in paths:
        path.unlink(missing_ok=True)
    return {"ok": True}


def export_output(row: DataExport):
    ready = (
        row.status == "ready"
        and row.file_key
        and row.expires_at
        and (aware(row.expires_at) > utcnow())
    )
    return {
        "id": row.id,
        "status": row.status,
        "download_url": f"/api/v1/me/export/{row.id}/download" if ready else None,
    }


async def create_export(*, user: User, db: AsyncSession):
    existing = await repository.find_active_export(db, user.id)
    if existing:
        return export_output(existing)
    row = DataExport(user_id=user.id)
    repository.add_export(db, row)
    await db.flush()
    from app.modules.jobs.service import dispatch_pending, enqueue

    await enqueue(db, "export", row.id)
    await db.commit()
    await dispatch_pending()
    return export_output(row)


async def get_export(*, user: User, db: AsyncSession):
    row = await repository.latest_export(db, user.id)
    return export_output(row) if row else {"id": None, "status": "none", "download_url": None}


async def download_export(*, export_id: str, user: User, db: AsyncSession):
    row = await repository.find_owned_export(db, export_id, user.id)
    if (
        not row
        or not export_output(row)["download_url"]
        or (not (settings.data_dir / (row.file_key or "")).is_file())
    ):
        raise AppError(404, "NOT_FOUND", "导出文件不存在或已过期，请重新导出")
    return settings.data_dir / (row.file_key or "")


def _serialize(row, fields):
    values = {}
    for field in fields:
        value = getattr(row, field)
        values[field] = aware(value).isoformat() if hasattr(value, "isoformat") else value
    return values


def _without_credentials(value):
    if isinstance(value, dict):
        return {
            key: _without_credentials(item)
            for key, item in value.items()
            if not any(
                part in key.lower()
                for part in ("password", "secret", "api_key", "token_hash", "model_routes")
            )
        }
    if isinstance(value, list):
        return [_without_credentials(item) for item in value]
    return value


@dataclass(frozen=True)
class ClientContext:
    user_agent: str = ""
    ip: str = ""
    received_at: float = 0
    refresh_token: str | None = None


@dataclass(frozen=True)
class DataOwner:
    export_data: Callable[
        [AsyncSession, str, dict[str, Any], list[tuple[Path, str]]], Awaitable[None]
    ]
    clear_data: Callable[[AsyncSession, str], Awaitable[list[Path]]]
    cleanup_expired: Callable[[AsyncSession], Awaitable[None]] | None = None


_data_owners: dict[str, DataOwner] = {}
_setup_initializer: Callable[[AsyncSession, str], Awaitable[None]] | None = None


def register_setup_initializer(callback: Callable[[AsyncSession, str], Awaitable[None]]) -> None:
    global _setup_initializer
    _setup_initializer = callback


def register_data_owner(
    name: str,
    *,
    export_data: Callable[
        [AsyncSession, str, dict[str, Any], list[tuple[Path, str]]], Awaitable[None]
    ],
    clear_data: Callable[[AsyncSession, str], Awaitable[list[Path]]],
    cleanup_expired: Callable[[AsyncSession], Awaitable[None]] | None = None,
) -> None:
    _data_owners[name] = DataOwner(export_data, clear_data, cleanup_expired)


async def authenticate_access(db: AsyncSession, token: str) -> tuple[User, str]:
    try:
        payload = decode_access(token)
    except Exception:
        raise AppError(401, "TOKEN_EXPIRED", "登录已过期，请重新登录") from None
    session_id, user_id = payload.get("sid"), payload.get("sub")
    if not isinstance(session_id, str) or not isinstance(user_id, str):
        raise AppError(401, "UNAUTHENTICATED", "登录已失效，请重新登录")
    session = await repository.get_session(db, session_id)
    user = await repository.get_user(db, user_id)
    if (
        not session
        or session.user_id != payload.get("sub")
        or session.revoked_at
        or (aware(session.expires_at) <= utcnow())
        or (not user)
        or (user.status != "active")
    ):
        raise AppError(401, "UNAUTHENTICATED", "登录已失效，请重新登录")
    return (user, session.id)


async def lock_user(db: AsyncSession, user_id: str):
    return await repository.lock_user(db, user_id)


async def _clear_data(db: AsyncSession, user_id: str) -> list[Path]:
    from app.modules.jobs.service import cancel_for_resources

    exports = (await repository.list_user_exports(db, user_id)).all()
    paths = [settings.data_dir / row.file_key for row in exports if row.file_key]
    await cancel_for_resources(db, [row.id for row in exports])
    for owner in _data_owners.values():
        paths.extend(await owner.clear_data(db, user_id))
    await repository.delete_user_exports(db, user_id)
    return paths


async def generate_export(identifier: str):
    async with async_session() as db:
        row = await repository.get_export_task(db, identifier)
        if not row or row.status not in ("pending", "generating"):
            return
        user = await repository.get_user(db, row.user_id)
        if not user:
            return
        row.status = "generating"
        await db.commit()
        data = {
            "version": "3",
            "exported_at": utcnow().isoformat(),
            "profile": user_output(user),
            "resumes": [],
            "interviews": [],
            "feedback": [],
            "knowledge_bases": [],
        }
        files: list[tuple[Path, str]] = []
        for owner in _data_owners.values():
            await owner.export_data(db, user.id, data, files)
        user_id = user.id
    data = _without_credentials(data)
    file_key = f"exports/{user_id}/{identifier}.zip"
    destination = settings.data_dir / file_key
    destination.parent.mkdir(parents=True, exist_ok=True)

    def create_zip():
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=2))
            for path, name in files:
                if path.is_file():
                    archive.write(path, name)

    await asyncio.to_thread(create_zip)
    async with async_session() as db:
        changed = await repository.complete_export(db, file_key, identifier)
        await db.commit()
        if cast(CursorResult, changed).rowcount != 1:
            destination.unlink(missing_ok=True)


async def cleanup_expired_files():
    async with async_session() as db:
        exports = (await repository.list_expired_exports(db)).all()
        for row in exports:
            (settings.data_dir / (row.file_key or "")).unlink(missing_ok=True)
            row.file_key = None
            row.status = "expired"
        for owner in _data_owners.values():
            if owner.cleanup_expired is not None:
                await owner.cleanup_expired(db)
        await db.commit()


def serialize_record(row, fields):
    return _serialize(row, fields)


async def validate_job(db, identifier, version):
    row = await repository.get_export_task(db, identifier)
    return bool(row and row.status in ("pending", "generating"))


async def execute_job(identifier, version, payload):
    await generate_export(identifier)


async def fail_job(db, identifier, version):
    await repository.fail_export_task(db, identifier)


async def job_outcome(db, identifier, version):
    return ("succeeded", None)


async def refresh_user(db, user):
    await repository.refresh_user(db, user)


async def reset_password(username: str, password: str) -> None:
    """Reset a local account and invalidate all login sessions in one transaction."""
    async with async_session() as db:
        user = await repository.find_user_by_username(db, username.lower())
        if user is None:
            raise AppError(404, "NOT_FOUND", "账号不存在")
        user.password_hash = await asyncio.to_thread(hash_password, password)
        user.failed_login_count = 0
        user.locked_until = None
        await repository.revoke_all_sessions(db, user.id)
        await put_setting(db, "login:" + token_hash(username.lower()), {"count": 0, "until": 0})
        await db.commit()


async def resolve_import_user(db: AsyncSession, user_id: str | None) -> str:
    """Resolve the explicit target or require one unambiguous active administrator."""
    if user_id is not None:
        return user_id
    accounts = await repository.active_admin_ids(db)
    if len(accounts) != 1:
        raise ValueError("存在多个管理员或没有管理员，请显式指定 --user-id")
    return accounts[0]
