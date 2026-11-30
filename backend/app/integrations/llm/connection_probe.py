"""Bounded model connection probe: HTTP/SSE only, with no database or module imports."""

import asyncio
import codecs
import json
import time

import httpx

from app.core.security import utcnow
from app.core.urls import runtime_provider_url

probe_deadline = asyncio.timeout


async def probe_connection(config: dict, *, mock_enabled: bool = False) -> dict:
    start = time.perf_counter()
    result: dict = {
        "ok": False,
        "latency_ms": 0,
        "message": "",
        "tested_at": utcnow().isoformat(),
        "supports_json": False,
        "supports_streaming": False,
        "supports_response_format": True,
    }
    if config["preset"] == "mock" and mock_enabled:
        result.update(
            ok=True, message="开发测试模型连接成功", supports_json=True, supports_streaming=True
        )
        result["latency_ms"] = 1
        return result
    headers = {"Authorization": "Bearer " + config["api_key"]} if config.get("api_key") else {}
    payload = {
        "model": config["model"],
        "messages": [
            {"role": "system", "content": 'Return exactly the JSON object {"ok":true}.'},
            {"role": "user", "content": "连接测试"},
        ],
        "temperature": 0,
        "max_tokens": 40,
        "stream": True,
        "response_format": {"type": "json_object"},
    }
    timeout_seconds = 60 if config["preset"] == "ollama" else 20
    try:
        async with probe_deadline(timeout_seconds):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_seconds, connect=5), follow_redirects=False
            ) as client:
                response = None
                for negotiation in range(2):
                    response = await client.send(
                        client.build_request(
                            "POST",
                            runtime_provider_url(
                                config["base_url"].rstrip("/") + "/chat/completions"
                            ),
                            headers=headers,
                            json=payload,
                        ),
                        stream=True,
                    )
                    if response.status_code in (400, 422) and (not negotiation):
                        from app.integrations.llm.providers import response_format_unsupported

                        error_content = bytearray()
                        async for chunk in response.aiter_bytes():
                            error_content.extend(chunk)
                            if len(error_content) > 65536:
                                break
                        if response_format_unsupported(response.status_code, bytes(error_content)):
                            result["supports_response_format"] = False
                            await response.aclose()
                            payload = {
                                key: value
                                for key, value in payload.items()
                                if key != "response_format"
                            }
                            continue
                    break
                assert response is not None
                try:
                    if response.status_code >= 300:
                        raise httpx.HTTPStatusError(
                            "model rejected request", request=response.request, response=response
                        )
                    chunks: list[str] = []
                    output_length = 0
                    response_size = 0
                    buffer = ""
                    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                    finished = False
                    async for body_chunk in response.aiter_bytes():
                        response_size += len(body_chunk)
                        if response_size > 65536:
                            raise ValueError("模型测试响应过长")
                        buffer += decoder.decode(body_chunk)
                        while "\n" in buffer:
                            line, buffer = buffer.split("\n", 1)
                            if not line.startswith("data:"):
                                continue
                            event = line[5:].strip()
                            if event == "[DONE]":
                                finished = True
                                break
                            try:
                                value = json.loads(event)
                            except json.JSONDecodeError as exc:
                                raise ValueError("模型测试返回无效事件") from exc
                            if not isinstance(value, dict) or value.get("error"):
                                raise ValueError("模型测试返回无效事件")
                            choices = value.get("choices")
                            if not isinstance(choices, list):
                                raise ValueError("模型测试返回无效内容")
                            if not choices:
                                continue
                            first = choices[0]
                            if not isinstance(first, dict) or not isinstance(
                                first.get("delta", {}), dict
                            ):
                                raise ValueError("模型测试返回无效内容")
                            text = first.get("delta", {}).get("content")
                            if text is not None and (not isinstance(text, str)):
                                raise ValueError("模型测试返回无效文字")
                            if text:
                                output_length += len(text)
                                if output_length > 4096:
                                    raise ValueError("模型测试输出过长")
                                chunks.append(text)
                        if finished:
                            break
                    content = "".join(chunks)
                    if not content:
                        raise ValueError("模型未返回有效的流式内容")
                    safe_content = (
                        content.replace(config["api_key"], "[密钥已隐藏]")
                        if config.get("api_key")
                        else content
                    )
                    result.update(ok=True, supports_streaming=True, message=safe_content[:200])
                    try:
                        result["supports_json"] = isinstance(json.loads(content), dict)
                    except ValueError:
                        result["message"] = (
                            "连接成功，但模型未返回有效 JSON；请选择支持结构化输出的模型"
                        )
                finally:
                    await response.aclose()
    except httpx.HTTPStatusError as error:
        code = error.response.status_code
        result["message"] = {
            401: "API Key 无效，请检查密钥",
            403: "模型服务拒绝访问，请检查权限",
            404: "模型或接口地址不存在，请检查 Base URL 和模型名",
            429: "模型服务限流，请稍后重试",
        }.get(code, f"模型服务返回 HTTP {code}，请检查配置或稍后重试")
    except (httpx.TimeoutException, TimeoutError):
        result["message"] = "模型连接超时，请检查地址、网络或本地模型是否已启动"
    except (httpx.RequestError, ValueError):
        result["message"] = "无法连接模型或返回格式不正确，请检查 Base URL 和模型名"
    result["latency_ms"] = round((time.perf_counter() - start) * 1000)
    if config.get("api_key"):
        result["message"] = result["message"].replace(config["api_key"], "[密钥已隐藏]")
    return result
