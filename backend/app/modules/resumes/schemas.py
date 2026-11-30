from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.core.schemas import Schema, UTCOutput


class DatedEntry(Schema):
    start: str = Field(default="", max_length=20)
    end: str = Field(default="", max_length=20)

    @model_validator(mode="after")
    def date_order(self):
        if (
            self.start
            and self.end
            and (self.end not in {"至今", "present", "现在"})
            and (self.end < self.start)
        ):
            raise ValueError("结束时间不能早于开始时间")
        return self


class Education(DatedEntry):
    school: str = Field(min_length=1, max_length=200)
    major: str = Field(default="", max_length=200)
    degree: str = Field(default="", max_length=50)


class Internship(DatedEntry):
    company: str = Field(min_length=1, max_length=200)
    role: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=5000)


class ResumeProject(DatedEntry):
    type: Literal["course", "project", "research", "competition"] = "project"
    name: str = Field(min_length=1, max_length=200)
    role: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=5000)
    tech_stack: list[str] = Field(default_factory=list, max_length=100)
    outcomes: str = Field(default="", max_length=3000)


class ParsedResume(Schema):
    education: list[Education] = Field(default_factory=list, max_length=30)
    internships: list[Internship] = Field(default_factory=list, max_length=30)
    projects: list[ResumeProject] = Field(default_factory=list, max_length=50)
    skills: list[str] = Field(default_factory=list, max_length=100)


class ResumePatch(Schema):
    parsed: ParsedResume | None = None
    confirmed: bool | None = None
    is_default: bool | None = None


class ResumeRetryInput(Schema):
    model_config_id: str | None = None


class ResumeOutput(UTCOutput):
    id: str
    file_name: str
    size: int
    mime: str
    parse_status: Literal["parsing", "parsed", "confirmed", "failed"]
    parsed: dict[str, Any]
    is_default: bool
    version: int
    confirmed_at: datetime | None
    created_at: datetime
    error_message: str | None


class ResumeList(BaseModel):
    items: list[ResumeOutput]
    next_cursor: str | None = None
