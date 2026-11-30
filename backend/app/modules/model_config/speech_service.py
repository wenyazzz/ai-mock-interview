"""Speech settings resolution and orchestration for saved model configurations."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import decrypt_secret
from app.integrations.speech import provider as transport
from app.modules.settings.service import get_setting

from . import repository


def capability_snapshot(speech: dict[str, Any]) -> dict[str, Any]:
    """Known transport capabilities, not a promise about a user's provider or device."""
    asr, tts = speech.get("asr", "browser"), speech.get("tts", "browser")
    return {
        "version": "speech_capabilities_v1",
        "asr": {
            "provider": asr,
            "incremental": "device_dependent"
            if asr == "browser"
            else "configured_unverified"
            if asr == "openai" and speech.get("asr_transport") == "realtime"
            else False,
            "final_result": asr != "disabled",
            "timestamps": None,
            "confidence": None,
            "format": "browser_text"
            if asr == "browser"
            else "pcm16_24000"
            if speech.get("asr_transport") == "realtime"
            else "complete_audio",
            "transport": speech.get("asr_transport", "batch"),
            "protocol": "openai_realtime_transcription_ga"
            if speech.get("asr_transport") == "realtime"
            else None,
        },
        "tts": {
            "provider": tts,
            "streaming": True if tts == "edge" else None if tts == "openai" else False,
            "cancel": True,
            "format": "mp3" if tts in ("edge", "openai") else "browser_audio",
        },
        "fallback": "visible_text",
        "natural_interruption": bool(speech.get("natural_interruption", False)),
        "device_validation": "pending",
    }


async def resolve_speech_provider(
    db: AsyncSession,
    kind: str,
    config_id: str | None = None,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    voice: str | None = None,
    speed: float | None = None,
) -> dict[str, Any]:
    """Internal provider contract: credentials remain in the server and are never an API response."""
    from app.integrations.llm.providers import normalize_base_url, same_provider_url

    from .schemas import SpeechSettings

    if kind not in ("asr", "tts"):
        raise AppError(422, "VALIDATION_FAILED", "语音服务类型无效")
    saved = await get_setting(db, "speech_settings", {})
    speech = {**SpeechSettings().model_dump(), **saved}
    cid = config_id or speech.get(kind + "_config_id")
    independent_url = speech.get(kind + "_base_url")
    explicit_url = bool(base_url and base_url.strip())
    # An explicit legacy selection is a temporary preview override; omitted selection uses saved settings.
    url = base_url if explicit_url else None if config_id else independent_url
    candidate = await repository.get_config(db, cid) if cid else None
    legacy = candidate if not url else None
    if candidate and base_url and not independent_url:
        try:
            if same_provider_url(base_url, candidate.base_url):
                legacy = candidate
        except ValueError:
            pass
    if config_id and not explicit_url and not candidate:
        raise AppError(404, "NOT_FOUND", "所选语音连接不存在，请重新选择")
    if not url and legacy:
        url = legacy.base_url
    if not url:
        raise AppError(
            409, "SPEECH_NOT_CONFIGURED", "请填写独立语音服务地址，或选择可复用的模型配置"
        )
    if speech.get(kind) != "openai" and not explicit_url and not config_id:
        raise AppError(409, "SPEECH_NOT_CONFIGURED", "请先在设置中选择并配置服务端语音")
    try:
        url = normalize_base_url(url)
    except ValueError as exc:
        raise AppError(
            422, "VALIDATION_FAILED", "请输入以 http:// 或 https:// 开头、不含凭据或参数的地址"
        ) from exc
    # A blank draft key keeps the independent key; legacy keys are used only with that legacy provider.
    same_independent = bool(independent_url and same_provider_url(independent_url, url))
    saved_key = decrypt_secret(speech.get(kind + "_api_key_enc")) if same_independent else ""
    key = api_key or (decrypt_secret(legacy.api_key_enc) if legacy else saved_key)
    if model is not None and (not model.strip() or len(model) > 100):
        raise AppError(422, "VALIDATION_FAILED", "语音模型名需要 1~100 个字符")
    if voice is not None and (not voice.strip() or len(voice) > 100):
        raise AppError(422, "VALIDATION_FAILED", "音色名称需要 1~100 个字符")
    if api_key is not None and len(api_key) > 4096:
        raise AppError(422, "VALIDATION_FAILED", "语音密钥过长")
    selected_speed = speed if speed is not None else speech.get("tts_speed", 1)
    if not 0.25 <= selected_speed <= 4:
        raise AppError(422, "VALIDATION_FAILED", "语速需要在 0.25~4 之间")
    return {
        "base_url": url,
        "api_key": key,
        "model": model or speech[kind + "_model"],
        "voice": voice or speech["tts_voice"],
        "speed": selected_speed,
        "preset": legacy.preset if legacy else "openai",
        "config_id": legacy.id if legacy else None,
    }


async def _tts_config(
    db: AsyncSession, config_id: str | None = None, **options: Any
) -> dict[str, Any]:
    speech = await get_setting(db, "speech_settings", {})
    selected = options.pop("provider", None)
    frozen = options.pop("resolved_config", None)
    if selected is None and not options.get("base_url") and not config_id:
        selected = speech.get("tts")
    if selected == "edge":
        return {
            "provider": "edge",
            "voice": options.get("voice") or speech.get("edge_voice", "zh-CN-XiaoxiaoNeural"),
            "speed": options.get("speed")
            if options.get("speed") is not None
            else speech.get("tts_speed", 1),
        }
    return frozen or await resolve_speech_provider(db, "tts", config_id, **options)


async def synthesize(
    db: AsyncSession, text: str, config_id: str | None = None, **options: Any
) -> tuple[bytes, str]:
    return await transport.synthesize(await _tts_config(db, config_id, **options), text)


async def synthesize_stream(
    db: AsyncSession, text: str, config_id: str | None = None, **options: Any
) -> tuple[AsyncIterator[bytes], str]:
    return await transport.synthesize_stream(await _tts_config(db, config_id, **options), text)


async def transcribe(
    db: AsyncSession,
    content: bytes,
    content_type: str,
    filename: str = "answer.webm",
    config_id: str | None = None,
    **options: Any,
) -> dict[str, str]:
    config = options.pop("resolved_config", None) or await resolve_speech_provider(
        db, "asr", config_id, **options
    )
    return await transport.transcribe(config, content, content_type.split(";")[0], filename)
