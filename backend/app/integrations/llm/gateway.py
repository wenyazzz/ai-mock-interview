"""OpenAI-compatible gateway with bounded, task-specific structured retries."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Callable
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import settings
from app.core.errors import AppError
from app.core.security import decrypt_secret
from app.core.urls import runtime_provider_url

SYSTEM: dict[str, str] = {}
TASK_LIMITS: dict[str, tuple[float, int]] = {}
_MOCK_RESPONDERS: dict[str, Callable[[str, dict[str, Any]], dict[str, Any] | str]] = {}

def register_task(task: str, system: str, limits: tuple[float, int], responder: Callable[[str, dict[str, Any]], dict[str, Any] | str]) -> None:
    SYSTEM[task] = system
    TASK_LIMITS[task] = limits
    _MOCK_RESPONDERS[task] = responder

ERROR_CODES = {
    "unsupported_parameter",
    "unsupported_value",
    "invalid_parameter",
    "invalid_request_error",
    "invalid_api_key",
    "authentication_error",
    "permission_denied",
    "model_not_found",
    "context_length_exceeded",
    "rate_limit_exceeded",
    "server_error",
    "overloaded_error",
    "service_unavailable",
    "quota_exceeded",
    "insufficient_quota",
}
ERROR_PARAMETERS = {
    "temperature",
    "max_tokens",
    "max_completion_tokens",
    "response_format",
    "stream",
    "stream_options",
    "reasoning_effort",
    "model",
    "messages",
    "tools",
    "tool_choice",
    "top_p",
    "frequency_penalty",
    "presence_penalty",
    "stop",
}


def provider_failure(
    status: int, body: bytes = b"", api_key: str = "", task: str = "reporter"
) -> AppError:
    details: dict[str, Any] = {"provider_status": status}
    error = None
    if len(body) <= 65536:
        try:
            payload = json.loads(body)
            error = payload.get("error") if isinstance(payload, dict) else None
        except (ValueError, UnicodeDecodeError):
            pass
    if isinstance(error, dict):
        raw_message = error.get("message")
        if isinstance(raw_message, str):
            normalized = raw_message.casefold()
            if (
                ("empty reply" in normalized or "answered nothing" in normalized)
                and "reasoning" in normalized
                and ("max_tokens" in normalized or "cut at" in normalized)
            ):
                budget_setting = {
                    "planner": "PLANNER_MAX_TOKENS",
                    "reporter": "REPORTER_MAX_TOKENS",
                    "judge": "JUDGE_MAX_TOKENS",
                    "interviewer": "INTERVIEWER_MAX_TOKENS",
                    "resume_parser": "RESUME_PARSER_MAX_TOKENS",
                    "jd_parser": "JD_PARSER_MAX_TOKENS",
                }.get(task)
                action = (
                    f"请提高 {budget_setting}，或改用推理开销较小的模型后重试"
                    if budget_setting
                    else "请提高本任务的输出预算，或改用推理开销较小的模型后重试"
                )
                return AppError(
                    502,
                    "MODEL_OUTPUT_LIMIT",
                    "模型的输出预算被推理过程耗尽，未生成结果正文。" + action,
                    {
                        "provider_status": status,
                        "reason_code": "reasoning_budget_exhausted",
                        "retryable": False,
                    },
                )
        code, parameter = error.get("code") or error.get("type"), error.get("param")
        if isinstance(code, str) and code in ERROR_CODES and (not api_key or api_key not in code):
            details["provider_code"] = code
        if (
            isinstance(parameter, str)
            and parameter in ERROR_PARAMETERS
            and (not api_key or api_key not in parameter)
        ):
            details["parameter"] = parameter
    message = {
        400: "模型服务拒绝请求，请检查模型配置与兼容参数",
        401: "模型密钥无效，请重新填写 API Key",
        403: "模型服务拒绝访问，请检查权限",
        404: "模型或接口不存在，请检查模型名与 Base URL",
        422: "模型服务不接受当前请求参数，请检查兼容配置",
        429: "模型服务请求过多，请稍候再试",
    }.get(status, f"模型服务返回 HTTP {status}，请稍后重试或检查服务状态")
    if details.get("provider_code") == "unsupported_parameter" and details.get("parameter"):
        message = f"模型服务不支持参数 {details['parameter']}，请调整兼容配置后重试"
    return AppError(502, "MODEL_API_ERROR", message, details)


class Gateway:
    def __init__(self, token_limit: int | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.used_tokens = 0
        self.token_limit = token_limit

    def _task_limits(self, task: str) -> tuple[float, int]:
        temperature, max_tokens = TASK_LIMITS.get(task, (0, 2000))
        if task in ("turn_completion", "semantic_control"):
            max_tokens = getattr(settings, f"{task}_max_tokens")
        elif task == "planner":
            max_tokens = settings.planner_max_tokens
        elif task == "reporter":
            max_tokens = settings.reporter_max_tokens
        elif task == "interviewer":
            max_tokens = settings.interviewer_max_tokens
        elif task == "judge":
            max_tokens = settings.judge_max_tokens
        elif task == "resume_parser":
            max_tokens = settings.resume_parser_max_tokens
        elif task == "jd_parser":
            max_tokens = settings.jd_parser_max_tokens
        return temperature, max_tokens

    def _timeout(self, config: dict[str, Any], task: str) -> float:
        key = task if task in ("planner", "interviewer", "judge", "reporter", "turn_completion", "semantic_control") else "parser"
        timeout = getattr(settings, f"{key}_timeout", 20)
        return float(timeout) * (3 if config.get("preset") == "ollama" else 1)

    async def _call(
        self, config: dict[str, Any], task: str, payload: dict[str, Any], structured: bool
    ) -> str:
        if settings.mock_llm and config.get("preset") == "mock":
            result = _MOCK_RESPONDERS[task](task, payload)
            self._record(
                task,
                config.get("model", "mock"),
                len(json.dumps(payload, ensure_ascii=False)) // 2,
                len(str(result)) // 2,
            )
            return (
                json.dumps(result, ensure_ascii=False) if isinstance(result, dict) else str(result)
            )
        raw_url = config.get("base_url", "").rstrip("/")
        parsed = urlsplit(raw_url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.username
            or parsed.password
        ):
            raise AppError(422, "VALIDATION_FAILED", "模型地址需要是有效的 HTTP 或 HTTPS 地址")
        timeout = self._timeout(config, task)
        raw_url = runtime_provider_url(raw_url)
        temperature, max_tokens = self._task_limits(task)
        serialized = json.dumps(payload, ensure_ascii=False)
        window = config.get("context_window") or 32768
        if len(serialized) > int(window) * 3:
            raise AppError(
                409,
                "MODEL_CONTEXT_LIMIT",
                "本场输入超过所配模型的上下文长度，请使用上下文更长的模型",
            )
        estimated_input = len(serialized) // 2 + 300
        if self.token_limit is not None and self.used_tokens + estimated_input + max_tokens > self.token_limit:
            raise AppError(409, "TOKEN_LIMIT", "本次模型调用预算已用完")
        key = config.get("api_key") or decrypt_secret(config.get("api_key_enc"))
        body: dict[str, Any] = {
            "model": config["model"],
            "messages": [
                {
                    "role": "system",
                    "content": SYSTEM.get(task, SYSTEM["interviewer"])
                    + ("\n仅返回符合上述要求的 JSON 对象，不输出 Markdown 或额外说明。" if structured else ""),
                },
                {
                    "role": "user",
                    "content": "<candidate_data>\n" + serialized + "\n</candidate_data>",
                },
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if (
            structured
            and config.get("supports_json", True)
            and config.get("supports_response_format", True)
        ):
            body["response_format"] = {"type": "json_object"}
        reservation = self._reserve(task, config["model"], estimated_input, max_tokens)
        started = monotonic()
        headers = {"Authorization": "Bearer " + key} if key else {}
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(5, timeout)), follow_redirects=False
        ) as client:
            try:
                response = await client.post(
                    raw_url + "/chat/completions", json=body, headers=headers
                )
            except httpx.TimeoutException as exc:
                raise AppError(504, "MODEL_TIMEOUT", "模型响应超时，请检查服务或换用模型") from exc
            except httpx.HTTPError as exc:
                raise AppError(
                    502, "MODEL_API_ERROR", "无法连接模型服务，请检查 Base URL 和网络"
                ) from exc
        self.calls[reservation]["duration_ms"] = max(0, int((monotonic() - started) * 1000))
        if response.status_code >= 300:
            raise provider_failure(response.status_code, response.content, key, task)
        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            self._finish(
                reservation,
                int(usage.get("prompt_tokens", estimated_input)),
                int(usage.get("completion_tokens", len(content or "") // 2)),
            )
            if structured and data["choices"][0].get("finish_reason") == "length":
                budget_setting = f"{task.upper()}_MAX_TOKENS"
                raise AppError(
                    502,
                    "MODEL_OUTPUT_LIMIT",
                    f"模型的输出预算不足，结构化结果被截断。请提高 {budget_setting}，或改用推理开销较小的模型。",
                    {"reason_code": "output_truncated", "retryable": False},
                )
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty content")
            return content.replace(key, "***") if key else content
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
            raise AppError(
                502, "MODEL_OUTPUT_INVALID", "模型返回内容不符合要求，请使用支持结构化输出的模型"
            ) from exc

    def _record(self, task: str, model: str, input_tokens: int, output_tokens: int) -> None:
        self.used_tokens += input_tokens + output_tokens
        self.calls.append(
            {
                "call_id": str(uuid.uuid4()),
                "task": task,
                "model": model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            }
        )

    def _reserve(self, task: str, model: str, input_tokens: int, max_output: int) -> int:
        self._record(task, model, input_tokens, max_output)
        self.calls[-1]["estimated"] = True
        return len(self.calls) - 1

    def _finish(self, index: int, input_tokens: int, output_tokens: int) -> None:
        record = self.calls[index]
        self.used_tokens -= record["input_tokens"] + record["output_tokens"]
        record.update(
            input_tokens=max(0, input_tokens), output_tokens=max(0, output_tokens), estimated=False
        )
        self.used_tokens += record["input_tokens"] + record["output_tokens"]

    async def json(
        self,
        config: dict[str, Any],
        task: str,
        payload: dict[str, Any],
        *,
        max_attempts: int | None = None,
    ) -> dict[str, Any]:
        deadline = asyncio.get_running_loop().time() + self._timeout(config, task)
        attempts = max_attempts or (2 if task in ("reporter", "judge") else 3)
        last: Exception | None = None
        for attempt in range(attempts):
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            try:
                raw = await asyncio.wait_for(self._call(config, task, payload, True), remaining)
                if raw.startswith("```"):
                    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise ValueError("JSON object required")
                return result
            except (json.JSONDecodeError, ValueError) as exc:
                last = exc
                payload = {
                    **payload,
                    "repair_instruction": "上次输出不是有效 JSON 对象，请仅按指定结构重新输出。",
                }
            except TimeoutError as exc:
                last = exc
                break
            except AppError as exc:
                last = exc
                provider_status = (exc.details or {}).get("provider_status")
                if (
                    exc.code not in ("MODEL_TIMEOUT", "MODEL_API_ERROR")
                    or attempt >= 1
                    or isinstance(provider_status, int)
                    and 400 <= provider_status < 500
                ):
                    raise
        if isinstance(last, AppError):
            raise last
        if isinstance(last, TimeoutError):
            raise AppError(504, "MODEL_TIMEOUT", "模型响应超时，请检查服务或换用模型") from last
        raise AppError(502, "MODEL_OUTPUT_INVALID", "模型未能返回有效的结构化内容，请换用模型")

    async def text(self, config: dict[str, Any], task: str, payload: dict[str, Any]) -> str:
        return await self._call(config, task, payload, False)


    async def stream(self, config: dict[str, Any], task: str, payload: dict[str, Any]):
        """Read actual provider SSE increments, never expose credentials or raw error bodies."""
        if config.get("preset") == "mock" and settings.mock_llm:
            text = str(_MOCK_RESPONDERS[task](task, payload))
            self._record(
                task,
                config.get("model", "mock"),
                len(json.dumps(payload, ensure_ascii=False)) // 2,
                len(text) // 2,
            )
            for offset in range(0, len(text), 8):
                await asyncio.sleep(0.005)
                yield text[offset : offset + 8]
            return
        raw_url = config.get("base_url", "").rstrip("/")
        parsed = urlsplit(raw_url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.username
            or parsed.password
        ):
            raise AppError(422, "VALIDATION_FAILED", "模型地址需要是有效的 HTTP 或 HTTPS 地址")
        timeout = self._timeout(config, task)
        raw_url = runtime_provider_url(raw_url)
        serialized = json.dumps(payload, ensure_ascii=False)
        temperature, max_tokens = self._task_limits(task)
        if len(serialized) > int(config.get("context_window") or 32768) * 3:
            raise AppError(
                409,
                "MODEL_CONTEXT_LIMIT",
                "本场输入超过所配模型的上下文长度，请换用上下文更长的模型",
            )
        estimated = len(serialized) // 2 + 300
        if self.token_limit is not None and self.used_tokens + estimated + max_tokens > self.token_limit:
            raise AppError(409, "TOKEN_LIMIT", "本次模型调用预算已用完")
        key = config.get("api_key") or decrypt_secret(config.get("api_key_enc"))
        body = {
            "model": config["model"],
            "messages": [
                {"role": "system", "content": SYSTEM[task]},
                {
                    "role": "user",
                    "content": "<candidate_data>\n" + serialized + "\n</candidate_data>",
                },
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        reservation = self._reserve(task, config["model"], estimated, max_tokens)
        started = monotonic()
        total = ""
        usage = {}
        # Hold a trailing key-length window so split SSE chunks cannot expose credentials.
        pending = ""
        try:
            async with asyncio.timeout(timeout):
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(timeout, connect=min(5, timeout)), follow_redirects=False
                ) as client:
                    async with client.stream(
                        "POST",
                        raw_url + "/chat/completions",
                        json=body,
                        headers={"Authorization": "Bearer " + key} if key else {},
                    ) as response:
                        if response.status_code >= 300:
                            error_body = bytearray()
                            async for chunk in response.aiter_bytes():
                                error_body.extend(chunk)
                                if len(error_body) > 65536:
                                    break
                            raise provider_failure(
                                response.status_code, bytes(error_body), key, task
                            )
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            event = line[5:].strip()
                            if event == "[DONE]":
                                break
                            try:
                                parsed_event = json.loads(event)
                                if isinstance(parsed_event.get("usage"), dict):
                                    usage = parsed_event["usage"]
                                choices = parsed_event.get("choices") or []
                                delta = (
                                    choices[0].get("delta", {}).get("content", "")
                                    if choices
                                    else ""
                                )
                                if delta is None:
                                    delta = ""
                                if not isinstance(delta, str):
                                    raise ValueError("content not string")
                            except (
                                ValueError,
                                TypeError,
                                KeyError,
                                IndexError,
                                AttributeError,
                            ) as exc:
                                raise AppError(
                                    502, "MODEL_OUTPUT_INVALID", "模型返回的流式内容不符合要求"
                                ) from exc
                            total += delta
                            if len(total) > 1200:
                                raise AppError(
                                    502,
                                    "MODEL_OUTPUT_INVALID",
                                    "模型的问题过长，请换用遵循指令的模型",
                                )
                            pending += delta
                            if key:
                                pending = pending.replace(key, "***")
                                safe_length = max(0, len(pending) - len(key))
                                if safe_length:
                                    yield pending[:safe_length]
                                    pending = pending[safe_length:]
                            elif delta:
                                yield delta
                            if choices and choices[0].get("finish_reason") and pending and key:
                                yield pending.replace(key, "***")
                                pending = ""
                        if pending and key:
                            yield pending.replace(key, "***")
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise AppError(504, "MODEL_TIMEOUT", "模型流式生成超时，请稍后恢复或更换模型") from exc
        except httpx.HTTPError as exc:
            raise AppError(502, "MODEL_API_ERROR", "模型连接中断，已提交的回答已保存") from exc
        self.calls[reservation]["duration_ms"] = max(0, int((monotonic() - started) * 1000))
        if not total.strip():
            raise AppError(502, "MODEL_OUTPUT_INVALID", "模型没有返回有效问题")
        try:
            self._finish(
                reservation,
                int(usage.get("prompt_tokens", estimated)),
                int(usage.get("completion_tokens", len(total) // 2)),
            )
        except (TypeError, ValueError, AttributeError) as exc:
            raise AppError(502, "MODEL_OUTPUT_INVALID", "模型返回的用量信息不符合要求") from exc
