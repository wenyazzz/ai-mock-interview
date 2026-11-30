"""Release service connections when application startup fails before serving requests."""

from unittest.mock import AsyncMock, Mock

import pytest
from redis.asyncio import Redis

from app import main
from app.core import rate_limit


async def test_startup_migration_failure_closes_redis_and_database(monkeypatch):
    redis = AsyncMock(spec=Redis)
    redis.ping = AsyncMock(return_value=True)
    stop_interviews = AsyncMock()
    dispose_database = AsyncMock()

    def fail_migration(*_args, **_kwargs):
        raise RuntimeError("synthetic migration failure")

    # Exercise the actual Redis connection lifecycle without touching a service.
    # Monkeypatch restores the original global client even when the assertion fails.
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(rate_limit.Redis, "from_url", lambda *_args, **_kwargs: redis)
    monkeypatch.setattr(main.command, "upgrade", fail_migration)
    monkeypatch.setattr(main.interview_service, "stop_interview_tasks", stop_interviews)
    monkeypatch.setattr(main, "engine", Mock(dispose=dispose_database))

    try:
        with pytest.raises(RuntimeError, match="synthetic migration failure"):
            async with main.lifespan(main.app):
                pytest.fail("Failed migrations must prevent the application from serving requests")

        redis.ping.assert_awaited_once()
        redis.aclose.assert_awaited_once()
        assert rate_limit._redis is None
        stop_interviews.assert_awaited_once()
        dispose_database.assert_awaited_once()
    finally:
        await rate_limit.close_limits()
