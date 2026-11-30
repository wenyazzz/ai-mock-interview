"""PostgreSQL persistence constraints and Redis behavior used by deployed services."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.core import security
from app.core.config import settings
from app.model_registry import AppSetting, Interview, InterviewTurn, User


def test_raw_local_key_is_reused_in_production(tmp_path, monkeypatch):
    key = bytes(range(32))
    path = tmp_path / ".app-secret"
    path.write_bytes(key)
    monkeypatch.setattr(settings, "app_secret_key", "")
    monkeypatch.setattr(settings, "app_secret_key_file", str(path))
    monkeypatch.setattr(settings, "environment", "production")
    assert security._secret() == key
    assert path.read_bytes() == key


def test_production_requires_an_explicit_persistent_key(monkeypatch):
    monkeypatch.setattr(settings, "app_secret_key", "")
    monkeypatch.setattr(settings, "app_secret_key_file", "")
    monkeypatch.setattr(settings, "environment", "production")
    with pytest.raises(RuntimeError, match="APP_SECRET_KEY_FILE"):
        security._secret()


async def test_postgres_jsonb_and_utc_round_trip(db):
    value = {"checked": False, "count": 0, "nested": {"value": None}, "items": ["中文", 2]}
    moment = datetime(2026, 11, 20, 1, 2, 3, 4, tzinfo=UTC)
    setting = AppSetting(key="persistence-test", value=value, updated_at=moment)
    db.add(setting)
    await db.commit()
    db.expire_all()

    loaded = await db.get(AppSetting, "persistence-test")
    assert loaded.value == value
    assert loaded.updated_at == moment
    assert loaded.updated_at.utcoffset() == timedelta(0)
    assert await db.scalar(select(func.pg_typeof(AppSetting.value)).where(AppSetting.key == loaded.key)) == "jsonb"
    assert await db.scalar(select(AppSetting.key).where(AppSetting.value["checked"].as_boolean().is_(False))) == loaded.key


async def test_postgres_partial_index_allows_only_one_active_interview(db):
    user = User(username="partial-index-user", nickname="测试", password_hash="synthetic")
    db.add(user)
    await db.flush()
    db.add(Interview(user_id=user.id, status="preparing"))
    await db.commit()

    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(Interview(user_id=user.id, status="ready"))
            await db.flush()

    db.add_all([
        Interview(user_id=user.id, status="completed"),
        Interview(user_id=user.id, status="in_progress", deleted_at=security.utcnow()),
    ])
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(Interview)) == 3


async def test_postgres_foreign_keys_reject_orphans_and_cascade_user_deletion(db):
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(Interview(user_id="missing-user"))
            await db.flush()

    user = User(username="cascade-user", nickname="测试", password_hash="synthetic")
    db.add(user)
    await db.flush()
    interview = Interview(user_id=user.id)
    db.add(interview)
    await db.flush()
    db.add(InterviewTurn(interview_id=interview.id, seq=1, role="assistant", content="合成问题"))
    await db.commit()
    await db.execute(delete(User).where(User.id == user.id))
    await db.commit()
    assert await db.scalar(select(func.count()).select_from(Interview)) == 0
    assert await db.scalar(select(func.count()).select_from(InterviewTurn)) == 0


async def test_redis_limit_is_atomic_and_survives_client_reconnection(db):
    from app.core.rate_limit import allow_request, clear_limits, close_limits

    redis = Redis.from_url(settings.redis_url)
    try:
        assert await redis.ping()
    finally:
        await redis.aclose()
    scope = f"storage-test-{uuid.uuid4().hex}"
    accepted = await asyncio.gather(*(allow_request(scope, "synthetic-user", 3, 3600) for _ in range(12)))
    assert sum(accepted) == 3

    await close_limits()
    clear_limits()
    assert not await allow_request(scope, "synthetic-user", 3, 3600)
