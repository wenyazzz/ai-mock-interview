import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Test entry points provide service URLs and must never read local secrets.
        env_file=None if os.environ.get("ENVIRONMENT") == "test" else ("../.env", ".env"),
        extra="ignore",
        hide_input_in_errors=True,
    )
    database_url: str = Field(
        default="postgresql+asyncpg://interview@127.0.0.1:55432/interview", repr=False
    )
    data_dir: Path = Path("./data")
    app_secret_key: str = ""
    app_secret_key_file: str = ""
    environment: str = "development"
    mock_llm: bool = False
    allow_registration: bool = False
    cookie_secure: bool = False
    redis_url: str = Field(default="redis://127.0.0.1:56379/0", repr=False)
    task_backend: Literal["celery", "disabled"] = "celery"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    planner_timeout: float = 60
    interviewer_timeout: float = 15
    judge_timeout: float = 30
    turn_completion_timeout: float = 6
    semantic_control_timeout: float = 8
    turn_completion_max_tokens: int = Field(default=2048, ge=256, le=8192)
    semantic_control_max_tokens: int = Field(default=2048, ge=256, le=8192)
    reporter_timeout: float = 120
    planner_max_tokens: int = Field(default=12000, ge=128, le=65536)
    interviewer_max_tokens: int = Field(default=2048, ge=128, le=32768)
    reporter_max_tokens: int = Field(default=16384, ge=128, le=65536)
    judge_max_tokens: int = Field(default=4096, ge=128, le=32768)
    parser_timeout: float = 90
    resume_parser_max_tokens: int = Field(default=8192, ge=128, le=65536)
    jd_parser_max_tokens: int = Field(default=4096, ge=128, le=32768)
    audio_retention_days: int = Field(default=30, ge=1)
    job_lease_seconds: int = 600
    depth_calibration_file: str = ""
    docker_host_gateway: str = ""

    @field_validator("database_url")
    @classmethod
    def require_postgresql(cls, value: str) -> str:
        try:
            url = make_url(value)
            if url.drivername == "postgresql+asyncpg" and url.database:
                return value
        except (ArgumentError, ValueError):
            pass
        raise ValueError(
            "DATABASE_URL 必须使用 PostgreSQL：postgresql+asyncpg://用户:密码@主机/数据库"
        )

    @field_validator("redis_url")
    @classmethod
    def require_redis(cls, value: str) -> str:
        try:
            url = urlsplit(value)
            if url.scheme in {"redis", "rediss"} and url.hostname and url.port != 0:
                return value
        except ValueError:
            pass
        raise ValueError("REDIS_URL 必须使用 redis:// 或 rediss:// 并指定主机")


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
