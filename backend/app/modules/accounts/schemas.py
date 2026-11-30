from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.schemas import Schema, UTCOutput


class LoginInput(Schema):
    username: str = Field(min_length=3, max_length=32, pattern="^[a-zA-Z0-9_]+$")
    password: str = Field(min_length=1, max_length=128)


class SetupInput(LoginInput):
    password: str = Field(min_length=8, max_length=128)
    nickname: str = Field(min_length=1, max_length=20)


class UserOutput(UTCOutput):
    model_config = ConfigDict(from_attributes=True)
    id: str
    username: str
    nickname: str
    role: str
    recruitment_stage: str
    target_city: str
    settings: dict[str, Any]
    created_at: datetime


class UserPreferences(Schema):
    save_audio: bool | None = None
    auto_record: bool | None = None
    silence_seconds: int | None = Field(default=None, ge=2, le=5)
    default_duration: Literal[15, 30, 45] | None = None
    default_type: Literal["general", "professional", "hr"] | None = None
    default_difficulty: Literal["junior", "mid", "senior"] | None = None
    default_persona: Literal["gentle", "standard", "pressure"] | None = None
    default_answer_mode: Literal["voice", "text"] | None = None


class UserPatch(Schema):
    nickname: str | None = Field(default=None, min_length=1, max_length=20)
    recruitment_stage: Literal["internship", "campus"] | None = None
    target_city: str | None = Field(default=None, max_length=50)
    settings: UserPreferences | None = None


class PasswordChange(Schema):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class PasswordConfirm(Schema):
    password: str = Field(min_length=1, max_length=128)


class ExportOutput(BaseModel):
    id: str | None
    status: str
    download_url: str | None = None


class SetupStatusOutput(BaseModel):
    account_exists: bool
    setup_completed: bool


class SetupCompleteOutput(BaseModel):
    setup_completed: bool
