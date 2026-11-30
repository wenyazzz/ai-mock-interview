from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.schemas import Schema, UTCOutput

ModelPreset = Literal[
    "custom", "lmstudio", "openai", "deepseek", "qwen", "zhipu", "moonshot", "ollama", "mock"
]


class ModelInput(Schema):
    name: str = Field(min_length=1, max_length=100)
    preset: ModelPreset = "openai"
    base_url: str = Field(min_length=1, max_length=1000)
    api_key: str = Field(default="", max_length=4096)
    model: str = Field(min_length=1, max_length=100)
    context_window: int | None = Field(default=None, ge=1024, le=2000000)
    test_token: str | None = None

    @field_validator("base_url")
    @classmethod
    def http_url(cls, value: str) -> str:
        from app.integrations.llm.providers import normalize_base_url

        return normalize_base_url(value)


class ModelPatch(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    preset: ModelPreset | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=1000)
    api_key: str | None = Field(default=None, max_length=4096)
    model: str | None = Field(default=None, min_length=1, max_length=100)
    context_window: int | None = Field(default=None, ge=1024, le=2000000)
    test_token: str | None = None

    @field_validator("base_url")
    @classmethod
    def http_url(cls, value: str | None) -> str | None:
        return ModelInput.http_url(value) if value else value


class ModelTestInput(Schema):
    id: str | None = None
    name: str = "连接测试"
    preset: ModelPreset = "openai"
    base_url: str | None = None
    api_key: str = Field(default="", max_length=4096)
    model: str | None = Field(default=None, max_length=100)
    context_window: int | None = None

    @field_validator("base_url")
    @classmethod
    def http_url(cls, value: str | None) -> str | None:
        return ModelInput.http_url(value) if value is not None else None

    @model_validator(mode="after")
    def validate_source(self):
        if not self.id:
            ModelInput.model_validate(self.model_dump(exclude={"id"}))
        return self


class ModelDiscoverInput(Schema):
    id: str | None = None
    preset: ModelPreset = "custom"
    base_url: str | None = Field(default=None, min_length=1, max_length=1000)
    api_key: str | None = Field(default=None, max_length=4096)
    speech_kind: Literal["asr", "tts"] | None = None

    @field_validator("base_url")
    @classmethod
    def valid_url(cls, value: str | None) -> str | None:
        return ModelInput.http_url(value) if value is not None else None

    @model_validator(mode="after")
    def has_source(self):
        if not self.id and (not self.speech_kind) and (not self.base_url):
            raise ValueError("请填写服务地址，或选择已保存的服务配置")
        return self


class DiscoveredModel(BaseModel):
    id: str
    name: str
    context_window: int | None = None


class ModelDiscoveryOutput(BaseModel):
    items: list[DiscoveredModel]
    base_url: str
    next_cursor: str | None = None


class AssignmentInput(Schema):
    assignments: dict[Literal["default", "interviewer", "judge", "reporter", "parser"], str | None]


class SpeechSettings(Schema):
    asr: Literal["browser", "openai", "disabled"] = "browser"
    tts: Literal["browser", "openai", "edge", "disabled"] = "browser"
    asr_config_id: str | None = None
    tts_config_id: str | None = None
    asr_base_url: str | None = Field(default=None, max_length=1000)
    tts_base_url: str | None = Field(default=None, max_length=1000)
    asr_api_key_last4: str = Field(default="", max_length=4)
    tts_api_key_last4: str = Field(default="", max_length=4)
    asr_model: str = Field(default="whisper-1", min_length=1, max_length=100)
    asr_transport: Literal["batch", "realtime"] = "batch"
    asr_realtime_model: str = Field(default="gpt-4o-mini-transcribe", min_length=1, max_length=100)
    tts_model: str = Field(default="tts-1", min_length=1, max_length=100)
    tts_voice: str = Field(default="alloy", min_length=1, max_length=100)
    browser_voice: str = Field(default="default", min_length=1, max_length=300)
    edge_voice: str = Field(default="zh-CN-XiaoxiaoNeural", min_length=1, max_length=100)
    tts_speed: float = Field(default=1, ge=0.25, le=4)
    tts_streaming: bool = True
    conservative_turn_end: bool = True
    natural_interruption: bool = False

    @field_validator("asr_base_url", "tts_base_url")
    @classmethod
    def speech_url(cls, value: str | None) -> str | None:
        if not value or not value.strip():
            return None
        from app.integrations.llm.providers import normalize_base_url

        return normalize_base_url(value)


class SpeechSettingsInput(SpeechSettings):
    asr_api_key: str | None = Field(default=None, max_length=4096)
    tts_api_key: str | None = Field(default=None, max_length=4096)


class SpeechSynthesisInput(Schema):
    text: str = Field(min_length=1, max_length=500)
    interview_id: str | None = Field(default=None, max_length=100)
    config_id: str | None = None
    model: str | None = Field(default=None, min_length=1, max_length=100)
    voice: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, max_length=1000)
    api_key: str | None = Field(default=None, max_length=4096)
    speed: float | None = Field(default=None, ge=0.25, le=4)
    provider: Literal["openai", "edge"] | None = None

    @field_validator("base_url")
    @classmethod
    def speech_url(cls, value: str | None) -> str | None:
        return SpeechSettings.speech_url(value)


class LastTestOutput(BaseModel):
    ok: bool
    latency_ms: int
    message: str
    tested_at: str
    supports_json: bool
    supports_streaming: bool
    supports_response_format: bool = True


class TestOutput(LastTestOutput):
    test_token: str


class ProviderOutput(UTCOutput):
    id: str
    name: str
    preset: str
    base_url: str
    model: str
    api_key_last4: str
    context_window: int | None
    version: int
    supports_json: bool
    last_test: LastTestOutput | None
    created_at: datetime


class PresetOutput(BaseModel):
    id: str
    name: str
    base_url: str
    model: str
    requires_key: bool


class ProviderList(BaseModel):
    items: list[ProviderOutput]
    next_cursor: str | None = None


class PresetList(BaseModel):
    items: list[PresetOutput]
    next_cursor: str | None = None


class AssignmentOutput(BaseModel):
    assignments: dict[str, str | None]
    resolved: dict[str, ProviderOutput | None]


class VoiceOutput(BaseModel):
    id: str
    name: str


class VoiceList(BaseModel):
    items: list[VoiceOutput]
    next_cursor: str | None = None
