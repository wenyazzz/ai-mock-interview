"""Provider URL normalization and bounded, authenticated model directory discovery."""

from __future__ import annotations

import asyncio
import json
import math
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.core.config import settings
from app.core.errors import AppError
from app.core.urls import runtime_provider_url

MAX_DIRECTORY_BYTES = 1024 * 1024
MAX_MODELS = 500
DISCOVERY_TIMEOUT = 15
known_endpoints = ("/chat/completions", "/audio/transcriptions", "/audio/speech", "/models")


def normalize_base_url(raw: str) -> str:
    value = raw.strip()
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError as error:
        raise ValueError("请输入有效的 HTTP 或 HTTPS 服务地址") from error
    if (
        len(value) > 1000
        or parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or any(character.isspace() or ord(character) < 32 for character in value)
        or "\\" in value
    ):
        raise ValueError("请输入以 http:// 或 https:// 开头、不含凭据或参数的地址")
    path = parsed.path.rstrip("/")
    for suffix in known_endpoints:
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def origin_url(base_url: str) -> str:
    parsed = urlsplit(base_url)
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))


def same_provider_url(left: str, right: str) -> bool:
    if not left or not right:
        return False
    a, b = normalize_base_url(left), normalize_base_url(right)
    if a == b:
        return True
    if origin_url(a) != origin_url(b):
        return False
    return {urlsplit(a).path, urlsplit(b).path} <= {"", "/v1"}


def _safe_text(value: str, api_key: str) -> str:
    return value.replace(api_key, "[密钥已隐藏]") if api_key else value


def _context(entry: dict[str, Any]) -> int | None:
    values = [
        entry.get(field)
        for field in ("context_window", "context_length", "max_context_length", "max_model_len")
    ]
    if isinstance(entry.get("limits"), dict):
        values.append(entry["limits"].get("context_window"))
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if 1 <= value <= 10000000 and math.isfinite(value) and float(value).is_integer():
            return int(value)
    return None


def parse_directory(
    payload: Any, *, native_ollama: bool = False, api_key: str = ""
) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        raise ValueError("模型目录需要 JSON 对象")
    records = payload.get("models" if native_ollama else "data")
    if not isinstance(records, list):
        raise ValueError("模型目录未返回列表")
    if len(records) > MAX_MODELS:
        raise ValueError("模型目录数量超过上限")
    models: dict[str, dict[str, Any]] = {}
    for entry in records:
        if not isinstance(entry, dict):
            raise ValueError("模型目录包含无效条目")
        identifier = entry.get("name") if native_ollama else entry.get("id")
        if native_ollama and not identifier:
            identifier = entry.get("model")
        if (
            not isinstance(identifier, str)
            or not 1 <= len(identifier.strip()) <= 100
            or any(ord(char) < 32 for char in identifier)
        ):
            raise ValueError("模型目录包含无效模型名")
        identifier = identifier.strip()
        if api_key and api_key in identifier:
            raise ValueError("模型目录包含敏感内容")
        name = entry.get("name") or entry.get("display_name") or identifier
        if not isinstance(name, str) or len(name) > 200:
            raise ValueError("模型目录包含无效显示名称")
        item = {
            "id": identifier,
            "name": _safe_text(name.strip() or identifier, api_key),
            "context_window": _context(entry),
        }
        if identifier not in models:
            models[identifier] = item
        elif models[identifier]["context_window"] is None and item["context_window"] is not None:
            models[identifier]["context_window"] = item["context_window"]
    return sorted(models.values(), key=lambda item: (item["id"].casefold(), item["id"]))


async def _directory_request(
    client: httpx.AsyncClient, url: str, api_key: str
) -> tuple[int, bytes]:
    headers = {"Authorization": "Bearer " + api_key} if api_key else {}
    async with client.stream("GET", runtime_provider_url(url), headers=headers) as response:
        if response.status_code != 200:
            return response.status_code, b""
        declared = response.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_DIRECTORY_BYTES:
            raise ValueError("模型目录响应过大")
        content = bytearray()
        async for chunk in response.aiter_bytes():
            content.extend(chunk)
            if len(content) > MAX_DIRECTORY_BYTES:
                raise ValueError("模型目录响应过大")
        return response.status_code, bytes(content)


def response_format_unsupported(status: int, body: bytes) -> bool:
    if status not in (400, 422) or len(body) > 65536:
        return False
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    error = payload.get("error") or payload.get("detail")
    fragments: list[str] = []

    def collect(value: Any):
        if isinstance(value, str):
            fragments.append(value)
        elif isinstance(value, dict):
            for key in ("message", "param", "code", "type", "loc", "msg"):
                if key in value:
                    collect(value[key])
        elif isinstance(value, list):
            for item in value[:30]:
                collect(item)

    collect(error)
    text = " ".join(fragments).casefold()
    return "response_format" in text and bool(
        re.search(
            r"unsupported|not support|not supported|unknown|unrecognized|unexpected|extra_forbidden|extra inputs|not permitted|does not support",
            text,
        )
    )


async def discover_models(
    base_url: str, api_key: str = "", preset: str = "custom"
) -> dict[str, Any]:
    canonical = normalize_base_url(base_url)
    if preset == "mock":
        if not settings.mock_llm:
            raise AppError(422, "VALIDATION_FAILED", "开发测试模型未启用")
        return {
            "items": [{"id": "mock-model", "name": "Mock（开发测试）", "context_window": 32768}],
            "base_url": canonical,
            "next_cursor": None,
        }
    endpoints = [(canonical + "/models", canonical, False)]
    root = origin_url(canonical)
    if not urlsplit(canonical).path:
        endpoints.append((root + "/v1/models", root + "/v1", False))
    if preset == "ollama":
        endpoints.append((root + "/api/tags", root + "/v1", True))
    status = None
    try:
        async with asyncio.timeout(DISCOVERY_TIMEOUT * (3 if preset == "ollama" else 1)):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(DISCOVERY_TIMEOUT, connect=5), follow_redirects=False
            ) as client:
                for endpoint, canonical, native in endpoints:
                    status, content = await _directory_request(client, endpoint, api_key)
                    if status in (404, 405):
                        continue
                    if status != 200:
                        message = {
                            401: "API Key 无效，请检查密钥",
                            403: "模型服务拒绝访问，请检查权限",
                            429: "模型服务限流，请稍后重试",
                        }.get(status, f"模型目录请求失败（HTTP {status}），请检查服务地址")
                        raise AppError(502, "MODEL_API_ERROR", message, {"provider_status": status})
                    payload = json.loads(content)
                    return {
                        "items": parse_directory(payload, native_ollama=native, api_key=api_key),
                        "base_url": canonical,
                        "next_cursor": None,
                    }
    except (TimeoutError, httpx.TimeoutException) as error:
        raise AppError(504, "MODEL_TIMEOUT", "获取模型列表超时，请检查服务是否已启动") from error
    except httpx.HTTPError as error:
        raise AppError(502, "MODEL_API_ERROR", "无法获取模型列表，请检查服务地址和网络") from error
    except (ValueError, TypeError, UnicodeDecodeError) as error:
        raise AppError(
            502, "MODEL_DISCOVERY_INVALID", "服务未返回有效的模型目录，请检查 OpenAI 兼容接口地址"
        ) from error
    raise AppError(
        502,
        "MODEL_DISCOVERY_UNSUPPORTED",
        "服务未提供模型列表接口，可以填写模型名后测试连接",
        {"provider_status": status},
    )
