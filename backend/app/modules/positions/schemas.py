from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.schemas import Schema, UTCOutput


class PositionInput(Schema):
    category: Literal["前端", "后端", "Agent", "算法", "具身智能", "其他"]
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=5000)
    skills: list[str] = Field(default_factory=list, max_length=100)
    default_jd: str = Field(default="", max_length=5000)
    enabled: bool = True

    @field_validator("skills")
    @classmethod
    def skill_limits(cls, value: list[str]) -> list[str]:
        if any(not skill.strip() or len(skill) > 100 for skill in value):
            raise ValueError("技能需要 1~100 个字符")
        return list(dict.fromkeys(skill.strip() for skill in value))


class PositionPatch(Schema):
    category: Literal["前端", "后端", "Agent", "算法", "具身智能", "其他"] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    skills: list[str] | None = Field(default=None, max_length=100)
    default_jd: str | None = Field(default=None, max_length=5000)
    enabled: bool | None = None


class JobInput(Schema):
    position_id: str | None = None
    jd_text: str = Field(default="", max_length=5000)
    company: str = Field(default="", max_length=50)
    title: str | None = Field(default=None, min_length=1, max_length=100)
    skills: list[str] | None = Field(default=None, max_length=100)
    assessment_summary: str | None = Field(default=None, max_length=5000)

    @model_validator(mode="after")
    def source(self):
        if not self.position_id and len(self.jd_text.strip()) < 50:
            raise ValueError("JD 内容太短，至少 50 字，或选择岗位模板")
        return self


class PositionOutput(UTCOutput):
    id: str
    category: str
    name: str
    description: str
    skills: list[str]
    default_jd: str
    builtin: bool
    enabled: bool
    updated_at: datetime


class PositionList(BaseModel):
    items: list[PositionOutput]
    next_cursor: str | None = None


class ParsedJob(BaseModel):
    skills: list[str] = Field(default_factory=list, max_length=100)
    responsibilities: list[str] = Field(default_factory=list, max_length=100)
    requirements: list[str] = Field(default_factory=list, max_length=100)
    bonus: list[str] = Field(default_factory=list, max_length=100)
    assessment_summary: str = Field(default="", max_length=5000)


class JobOutput(BaseModel):
    id: str
    position_id: str | None
    title: str
    company: str
    jd_text: str
    parsed: ParsedJob


class JobParsedPatch(Schema):
    skills: list[str] | None = Field(default=None, max_length=100)
    assessment_summary: str | None = Field(default=None, max_length=5000)

    @field_validator("skills")
    @classmethod
    def valid_skills(cls, value: list[str] | None) -> list[str] | None:
        return PositionInput.skill_limits(value) if value is not None else None


class JobPatch(Schema):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    company: str | None = Field(default=None, max_length=50)
    parsed: JobParsedPatch | None = None
