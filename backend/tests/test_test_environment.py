"""Refuse destructive test setup unless both isolated service targets are explicit."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("database_url", "redis_url", "expected"),
    [
        (None, "redis://127.0.0.1:1/15", "TEST_DATABASE_URL"),
        ("postgresql+asyncpg://test@127.0.0.1:1/interview", "redis://127.0.0.1:1/15", "TEST_DATABASE_URL"),
        ("postgresql+asyncpg://test@127.0.0.1:1/interview_test?database=interview", "redis://127.0.0.1:1/15", "TEST_DATABASE_URL"),
        ("postgresql+asyncpg://test@127.0.0.1:1/interview_test", "redis://127.0.0.1:1/0", "TEST_REDIS_URL"),
        ("postgresql+asyncpg://test@127.0.0.1:1/interview_test", "redis://127.0.0.1:1/15?db=0", "TEST_REDIS_URL"),
    ],
)
def test_test_setup_rejects_unsafe_targets_before_connecting(tmp_path, database_url, redis_url, expected):
    environment = {
        **os.environ,
        "DATABASE_URL": "postgresql+asyncpg://daily@127.0.0.1:1/interview",
        "TEST_REDIS_URL": redis_url,
    }
    environment.pop("TEST_DATABASE_URL", None)
    if database_url is not None:
        environment["TEST_DATABASE_URL"] = database_url
    conftest = Path(__file__).with_name("conftest.py")
    result = subprocess.run(
        [sys.executable, "-c", "import runpy, sys; runpy.run_path(sys.argv[1])", str(conftest)],
        cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode != 0
    assert f"UsageError: 必须显式设置 {expected}" in result.stderr
    assert "ConnectionRefusedError" not in result.stderr
    assert "postgresql+asyncpg://daily" not in result.stderr
