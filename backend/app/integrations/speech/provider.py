"""Audio provider transports; inputs are resolved configuration and byte content."""

from __future__ import annotations

import io
import wave
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any

import httpx

from app.core.config import settings
from app.core.errors import AppError
from app.core.urls import runtime_provider_url

from . import neural


def _audio_valid(content: bytes, mime: str) -> bool:
    if mime == "audio/webm":
        return content.startswith(b"\x1aE\xdf\xa3")
    if mime in ("audio/mp4", "audio/x-m4a"):
        return b"ftyp" in content[:32]
    if mime == "audio/ogg":
        return content.startswith(b"OggS")
    if mime in ("audio/wav", "audio/x-wav"):
        if not content.startswith(b"RIFF") or content[8:12] != b"WAVE":
            return False
        try:
            with wave.open(io.BytesIO(content)) as audio:
                return audio.getnframes() / audio.getframerate() <= 240
        except (wave.Error, EOFError, ZeroDivisionError):
            return False
    if mime in ("audio/mpeg", "audio/mp3"):
        return content.startswith(b"ID3") or content[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
    return False


async def transcribe(
    config: dict[str, Any], content: bytes, mime: str, filename: str = "answer.webm"
) -> dict[str, str]:
    if len(content) > 20 * 1024 * 1024:
        raise AppError(422, "FILE_TOO_LARGE", "单次录音不能超过 20 MB")
    if not _audio_valid(bytes(content), mime):
        raise AppError(422, "FILE_TYPE_NOT_ALLOWED", "录音格式不正确，请使用 WebM、MP4、WAV 或 OGG")
    if config["preset"] == "mock" and settings.mock_llm:
        return {"text": "我负责实现和验证，比较两种方案后进行测试。"}
    key = config["api_key"]
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(45, connect=5), follow_redirects=False
        ) as client:
            response = await client.post(
                runtime_provider_url(config["base_url"] + "/audio/transcriptions"),
                headers={"Authorization": "Bearer " + key} if key else {},
                data={"model": config["model"], "language": "zh"},
                files={"file": (filename or "answer.webm", bytes(content), mime)},
            )
    except httpx.TimeoutException as exc:
        raise AppError(504, "ASR_UNAVAILABLE", "语音识别响应超时，可以改用文字作答") from exc
    except httpx.HTTPError as exc:
        raise AppError(502, "ASR_UNAVAILABLE", "无法连接语音识别服务，可以改用文字作答") from exc
    if response.status_code >= 300:
        raise AppError(
            502, "ASR_UNAVAILABLE", "语音识别服务不可用，请检查音频模型和密钥，或改用文字作答"
        )
    try:
        text = response.json()["text"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError("no text")
        if len(text) > 1500:
            raise AppError(422, "ANSWER_TOO_LONG", "转写超过 1500 字，请编辑后提交")
        return {"text": text.replace(key, "***") if key else text}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise AppError(502, "ASR_UNAVAILABLE", "语音识别未返回有效文字，可以改用文字作答") from exc


async def synthesize(config: dict[str, Any], text: str) -> tuple[bytes, str]:
    if config.get("provider") == "edge":
        return await neural.synthesize(text, config["voice"], config["speed"]), "audio/mpeg"
    if config["preset"] == "mock" and settings.mock_llm:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(24000)
            audio.writeframes(b"\0\0" * 2400)
        return buffer.getvalue(), "audio/wav"
    key = config["api_key"]
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=5), follow_redirects=False
        ) as client:
            response = await client.post(
                runtime_provider_url(config["base_url"] + "/audio/speech"),
                headers={"Authorization": "Bearer " + key} if key else {},
                json={
                    "model": config["model"],
                    "voice": config["voice"],
                    "speed": config["speed"],
                    "input": text,
                    "response_format": "mp3",
                },
            )
    except httpx.HTTPError as exc:
        raise AppError(502, "TTS_UNAVAILABLE", "语音播报暂不可用，可以阅读问题文字") from exc
    if (
        response.status_code >= 300
        or len(response.content) > 8 * 1024 * 1024
        or not response.headers.get("content-type", "").startswith("audio/")
    ):
        raise AppError(502, "TTS_UNAVAILABLE", "语音播报暂不可用，请检查合成模型和密钥")
    return response.content, response.headers["content-type"]


async def synthesize_stream(config: dict[str, Any], text: str) -> tuple[AsyncIterator[bytes], str]:
    if config.get("provider") == "edge":
        source = neural.stream(
            text,
            config["voice"],
            config["speed"],
        )
    else:
        if config["preset"] == "mock" and settings.mock_llm:
            content, _ = await synthesize(config, text)

            async def mock_audio() -> AsyncIterator[bytes]:
                yield content

            return mock_audio(), "audio/wav"

        async def remote_audio() -> AsyncGenerator[bytes]:
            key = config["api_key"]
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(30, connect=5), follow_redirects=False
                ) as client:
                    async with client.stream(
                        "POST",
                        runtime_provider_url(config["base_url"] + "/audio/speech"),
                        headers={"Authorization": "Bearer " + key} if key else {},
                        json={
                            "model": config["model"],
                            "voice": config["voice"],
                            "speed": config["speed"],
                            "input": text,
                            "response_format": "mp3",
                        },
                    ) as response:
                        mime = response.headers.get("content-type", "").split(";")[0]
                        if response.status_code >= 300 or mime not in ("audio/mpeg", "audio/mp3"):
                            raise AppError(
                                502,
                                "TTS_UNAVAILABLE",
                                "此服务未返回可流式播放的 MP3，请使用完整音频播放",
                            )
                        length = 0
                        async for chunk in response.aiter_bytes(16384):
                            length += len(chunk)
                            if length > 8 * 1024 * 1024:
                                raise AppError(502, "TTS_UNAVAILABLE", "语音超过单次大小限制")
                            if chunk:
                                yield chunk
            except httpx.HTTPError as exc:
                raise AppError(502, "TTS_UNAVAILABLE", "语音连接中断，完整问题仍可阅读") from exc

        source = remote_audio()
    try:
        first = await anext(source)
    except StopAsyncIteration as exc:
        raise AppError(502, "TTS_UNAVAILABLE", "语音服务未返回音频") from exc
    except BaseException:
        await source.aclose()
        raise

    async def chunks() -> AsyncIterator[bytes]:
        try:
            yield first
            async for chunk in source:
                yield chunk
        finally:
            await source.aclose()

    return chunks(), "audio/mpeg"
