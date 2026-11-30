from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.core.schemas import UTCOutput

Role = Literal["backend", "agent", "frontend", "algorithm", "embodied", "general"]
QuestionType = Literal["knowledge", "scenario"]
FollowUpText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Difficulty = Literal["junior", "mid", "senior"]
QuestionStatus = Literal["draft", "active", "archived"]
ItemText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def no_null_bytes(cls, value):
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("文本不能包含空字节")
        if isinstance(value, list) and any(
            isinstance(item, str) and "\x00" in item for item in value
        ):
            raise ValueError("文本不能包含空字节")
        return value


class BaseInput(Input):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    role: Role = "general"


class BasePatch(Input):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    role: Role | None = None


class BaseOutput(UTCOutput):
    id: str
    name: str
    description: str
    role: str
    document_count: int
    question_count: int
    active_question_count: int
    created_at: datetime
    updated_at: datetime


class BaseList(BaseModel):
    items: list[BaseOutput]
    total: int


class DocumentInput(Input):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=20, max_length=200000)
    source_url: str = Field(default="", max_length=2000)
    source_version: str = Field(default="", max_length=100)
    license: str = Field(default="", max_length=200)

    @field_validator("source_url")
    @classmethod
    def safe_source_url(cls, value: str) -> str:
        if value:
            parsed = urlsplit(value)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError("来源链接只支持不包含凭据的 HTTP 或 HTTPS 地址")
        return value


class ChunkOutput(BaseModel):
    id: str
    position: int
    content: str


class DocumentOutput(UTCOutput):
    id: str
    knowledge_base_id: str
    title: str
    file_name: str
    content_hash: str
    source_url: str
    source_version: str
    license: str
    status: str
    chunk_count: int
    created_at: datetime


class DocumentDetail(DocumentOutput):
    content: str
    chunks: list[ChunkOutput]


class DocumentList(BaseModel):
    items: list[DocumentOutput]
    total: int


class SourceRef(Input):
    chunk_id: str = Field(min_length=1, max_length=36)
    quote: str = Field(min_length=1, max_length=2000)


class QuestionInput(Input):
    question: str = Field(min_length=10, max_length=120)
    question_type: QuestionType = "knowledge"
    reference_answer: str = Field(default="", max_length=12000)
    key_points: list[ItemText] = Field(default_factory=list, max_length=12)
    scoring_rubric: list[ItemText] = Field(default_factory=list, max_length=12)
    follow_ups: list[FollowUpText] = Field(default_factory=list, max_length=5)
    source_refs: list[SourceRef] = Field(default_factory=list, max_length=12)
    difficulty: Difficulty = "junior"
    status: QuestionStatus = "draft"


class QuestionPatch(Input):
    question: str | None = Field(default=None, min_length=10, max_length=120)
    question_type: QuestionType | None = None
    reference_answer: str | None = Field(default=None, max_length=12000)
    key_points: list[ItemText] | None = Field(default=None, max_length=12)
    scoring_rubric: list[ItemText] | None = Field(default=None, max_length=12)
    follow_ups: list[FollowUpText] | None = Field(default=None, max_length=5)
    source_refs: list[SourceRef] | None = Field(default=None, max_length=12)
    difficulty: Difficulty | None = None
    status: QuestionStatus | None = None
    version: int | None = Field(default=None, ge=1)


class QuestionOutput(UTCOutput):
    id: str
    knowledge_base_id: str
    question: str
    question_type: QuestionType
    reference_answer: str
    key_points: list[str]
    scoring_rubric: list[str]
    follow_ups: list[str]
    source_refs: list[SourceRef]
    difficulty: Difficulty
    status: QuestionStatus
    origin: str
    version: int
    created_at: datetime
    updated_at: datetime


class QuestionList(BaseModel):
    items: list[QuestionOutput]
    total: int


class SearchInput(Input):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=6, ge=1, le=20)


class SearchHit(BaseModel):
    chunk_id: str
    document_id: str
    title: str
    text: str
    source_url: str
    source_version: str
    license: str
    score: float


class SearchOutput(BaseModel):
    items: list[SearchHit]
    total: int
    search_mode: Literal["keyword"] = "keyword"


class AskInput(Input):
    question: str = Field(min_length=2, max_length=500)


class AskOutput(BaseModel):
    answer: str
    citations: list[SearchHit]
    has_evidence: bool


class GenerationInput(Input):
    question_type: QuestionType = "knowledge"
    count: int = Field(default=5, ge=1, le=10)
    difficulty: Difficulty = "junior"
    topic: str = Field(default="", max_length=500)


class GenerationOutput(UTCOutput):
    id: str
    knowledge_base_id: str
    status: Literal["pending", "running", "succeeded", "failed"]
    question_type: QuestionType
    requested_count: int
    generated_count: int
    difficulty: Difficulty
    topic: str
    version: int
    error: str | None
    created_at: datetime
    updated_at: datetime


class GenerationList(BaseModel):
    items: list[GenerationOutput]
    total: int
