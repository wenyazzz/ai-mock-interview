from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_serializer


class UTCOutput(BaseModel):
    @field_serializer("created_at", "updated_at", "confirmed_at", check_fields=False)
    def utc_date(self, value: datetime | None):
        if value is None:
            return None
        return (value.replace(tzinfo=UTC) if value.tzinfo is None else value).isoformat()


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class SuccessOutput(BaseModel):
    ok: bool


class HealthOutput(BaseModel):
    status: Literal["ok"]
    mock_llm: bool


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorBody
