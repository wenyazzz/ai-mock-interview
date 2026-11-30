"""Storage configuration must fail before connecting to an unsupported service."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize(
    "url",
    [
        "sqlite+aiosqlite:///data.db",
        "mysql+aiomysql://user:private-password@localhost/interview",
        "postgresql://user:private-password@localhost/interview",
        "postgresql+asyncpg://user:private-password@localhost/",
        "not-a-database-url",
    ],
)
def test_rejects_unsupported_database_urls_without_exposing_credentials(url):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url=url)
    assert "PostgreSQL" in str(error.value)
    assert "private-password" not in str(error.value)


def test_accepts_async_postgresql_url():
    url = "postgresql+asyncpg://user:private-password@localhost/interview_test"
    config = Settings(_env_file=None, database_url=url)
    assert config.database_url == url
    assert "private-password" not in repr(config)


@pytest.mark.parametrize("url", ["memory://", "http://localhost:6379", "redis://"])
def test_rejects_non_redis_brokers(url):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, redis_url=url)


def test_defaults_to_celery(monkeypatch):
    monkeypatch.delenv("TASK_BACKEND", raising=False)
    assert Settings(_env_file=None).task_backend == "celery"


def test_rejects_in_process_task_backend():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, task_backend="local")
