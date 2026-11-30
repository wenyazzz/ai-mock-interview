"""Chinese neural voices through Edge's online speech service."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncGenerator
from typing import Any

import edge_tts

from app.core.errors import AppError

_voice_cache: tuple[float, list[dict[str, str]]] | None = None
_voice_names = {
    "zh-CN-XiaoxiaoNeural": "晓晓 · 女声 · 普通话",
    "zh-CN-YunxiNeural": "云希 · 男声 · 普通话",
    "zh-CN-XiaoyiNeural": "晓伊 · 女声 · 普通话",
    "zh-CN-YunjianNeural": "云健 · 男声 · 普通话",
    "zh-CN-YunyangNeural": "云扬 · 男声 · 普通话",
    "zh-CN-YunxiaNeural": "云夏 · 男声 · 普通话",
}


def validate_voice(voice: str) -> str:
    if (
        not isinstance(voice, str)
        or len(voice) > 100
        or not re.fullmatch(r"zh-(?:[A-Z]{2}|[A-Z]{2}-[a-z]+)-[A-Za-z]+Neural", voice)
    ):
        raise AppError(422, "VALIDATION_FAILED", "请选择服务提供的中文神经音色")
    return voice


async def voices() -> dict[str, Any]:
    global _voice_cache
    now = time.monotonic()
    if _voice_cache and now - _voice_cache[0] < 3600:
        return {"items": _voice_cache[1], "next_cursor": None}
    try:
        async with asyncio.timeout(15):
            catalog = await edge_tts.list_voices()
        if not isinstance(catalog, list) or len(catalog) > 10000:
            raise ValueError("invalid voice directory")
        result: list[dict[str, str]] = []
        seen: set[str] = set()
        for voice in catalog:
            if not isinstance(voice, dict):
                raise ValueError("invalid voice entry")
            identifier = voice.get("ShortName", "")
            locale = voice.get("Locale", "")
            if not isinstance(locale, str) or len(locale) > 40:
                raise ValueError("invalid voice locale")
            if not locale.startswith("zh-"):
                continue
            validate_voice(identifier)
            if identifier in seen:
                continue
            seen.add(identifier)
            if len(seen) > 200:
                raise ValueError("too many Chinese voices")
            result.append(
                {
                    "id": identifier,
                    "name": _voice_names.get(identifier, f"{identifier} · {locale}"),
                }
            )
        result.sort(
            key=lambda item: (
                item["id"] not in ("zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural"),
                item["id"],
            )
        )
        if not result:
            raise ValueError("no Chinese neural voices")
        _voice_cache = now, result
        return {"items": result, "next_cursor": None}
    except Exception as exc:
        raise AppError(502, "TTS_UNAVAILABLE", "无法获取在线神经音色，请检查网络后重试") from exc


async def synthesize(text: str, voice: str, speed: float) -> bytes:
    return b"".join([chunk async for chunk in stream(text, voice, speed)])


async def stream(text: str, voice: str, speed: float) -> AsyncGenerator[bytes]:
    validate_voice(voice)
    if (
        not isinstance(text, str)
        or not 1 <= len(text.strip()) <= 500
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text)
    ):
        raise AppError(422, "VALIDATION_FAILED", "语音文本需要 1~500 字，且不能包含控制字符")
    if not 0.25 <= speed <= 4:
        raise AppError(422, "VALIDATION_FAILED", "语速需要在 0.25～4 之间")
    rate = f"{round((speed - 1) * 100):+d}%"
    try:
        length = 0
        async with asyncio.timeout(30):
            speech = edge_tts.Communicate(
                text, voice=voice, rate=rate, connect_timeout=5, receive_timeout=20
            )
            async for chunk in speech.stream():
                if chunk["type"] != "audio":
                    continue
                length += len(chunk["data"])
                if length > 8 * 1024 * 1024:
                    raise ValueError("speech audio too large")
                yield chunk["data"]
        if not length:
            raise ValueError("empty audio")
    except Exception as exc:
        raise AppError(
            502, "TTS_UNAVAILABLE", "在线神经语音暂时不可用，请检查网络后重试；问题文字仍可阅读"
        ) from exc
