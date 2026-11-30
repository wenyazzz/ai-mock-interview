import asyncio
import os
import re
import tempfile
import uuid
from contextlib import contextmanager
from urllib.parse import urlsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.engine import make_url


def _test_database_url() -> str:
    value = os.environ.get("TEST_DATABASE_URL", "")
    try:
        url = make_url(value)
        valid = (
            url.drivername == "postgresql+asyncpg"
            and url.host
            and re.fullmatch(r"[A-Za-z0-9_]+_test", url.database or "")
            and not url.query
        )
    except Exception:
        valid = False
    if not valid:
        raise pytest.UsageError(
            "必须显式设置 TEST_DATABASE_URL，使用 postgresql+asyncpg、以 _test 结尾的专用测试库且不含查询参数。"
            "可从项目根目录运行 bash scripts/test-backend.sh。"
        )
    return value


def _test_redis_url() -> str:
    value = os.environ.get("TEST_REDIS_URL", "")
    try:
        url = urlsplit(value)
        valid = (
            url.scheme in {"redis", "rediss"}
            and url.hostname
            and url.path == "/15"
            and not url.query
            and not url.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        raise pytest.UsageError(
            "必须显式设置 TEST_REDIS_URL，使用独立测试 Redis 的数据库 /15，且不含查询参数。"
        )
    return value


# Validate both targets before importing the application or opening a connection.
TEST_DATABASE_URL = _test_database_url()
TEST_REDIS_URL = _test_redis_url()
_test_storage = tempfile.TemporaryDirectory(prefix="mock-interview-tests-")
os.environ.update(
    DATABASE_URL=TEST_DATABASE_URL,
    REDIS_URL=TEST_REDIS_URL,
    DATA_DIR=_test_storage.name,
    ENVIRONMENT="test",
    APP_SECRET_KEY="pytest-only-isolated-secret",
    APP_SECRET_KEY_FILE="",
    MOCK_LLM="true",
    TASK_BACKEND="disabled",
    LLM_BASE_URL="",
    LLM_API_KEY="",
    LLM_MODEL="",
    DEPTH_CALIBRATION_FILE="",
)

# Application imports must happen after the test target and environment guards.
from app import model_registry  # noqa: E402, F401
from app.bootstrap import configure_application  # noqa: E402
from app.core.database import Base, async_session, engine  # noqa: E402

configure_application()


def pytest_sessionfinish():
    _test_storage.cleanup()


async def reset_storage(*, create_tables: bool):
    from app.core.rate_limit import clear_limits, close_limits

    await close_limits()
    clear_limits()
    redis = Redis.from_url(TEST_REDIS_URL)
    try:
        await redis.flushdb()
    finally:
        await redis.aclose()
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        if create_tables:
            await connection.run_sync(Base.metadata.create_all)


@pytest_asyncio.fixture
async def db():
    from app.core.rate_limit import close_limits
    from app.modules.interviews.service import stop_interview_tasks

    try:
        await reset_storage(create_tables=True)
        async with async_session() as session:
            yield session
    finally:
        await stop_interview_tasks()
        await close_limits()
        # Each pytest function has its own event loop. asyncpg connections must
        # be closed on that loop rather than reused by the next test.
        await engine.dispose()


@pytest.fixture
def flow_client():
    from app.core.rate_limit import close_limits
    from app.main import app

    async def prepare():
        try:
            await reset_storage(create_tables=False)
        finally:
            await engine.dispose()

    asyncio.run(prepare())
    # The application lifespan applies Alembic migrations and seeds positions.
    # All application connections are created and closed on this portal's loop.
    with TestClient(app) as client:
        try:
            yield client
        finally:
            client.portal.call(close_limits)


@pytest.fixture
def postgres_database():
    """Create fresh databases for migration tests; never reuse or drop a supplied name."""
    admin_url = make_url(TEST_DATABASE_URL).set(drivername="postgresql")

    async def execute_admin(statement):
        connection = await asyncpg.connect(admin_url.render_as_string(hide_password=False))
        try:
            await connection.execute(statement)
        finally:
            await connection.close()

    @contextmanager
    def database():
        name = f"migration_{uuid.uuid4().hex}_test"
        asyncio.run(execute_admin(f'CREATE DATABASE "{name}"'))
        try:
            yield make_url(TEST_DATABASE_URL).set(database=name).render_as_string(hide_password=False)
        finally:
            asyncio.run(execute_admin(f'DROP DATABASE "{name}" WITH (FORCE)'))

    return database


@pytest_asyncio.fixture
async def client(db):
    from app.main import app
    from app.modules.positions.service import seed_positions

    await seed_positions(db)
    await db.commit()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest_asyncio.fixture
async def admin(client):
    response = await client.post(
        "/api/v1/setup",
        json={"username": "test_admin", "password": "test-password-123", "nickname": "测试者"},
    )
    assert response.status_code == 201, response.text
    return response.json()
