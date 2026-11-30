"""Keep actionable provider failures without exposing credential or candidate content."""

import json

import httpx
import pytest

from app.core.errors import AppError
from app.integrations.llm import gateway as gateway_module
from app.integrations.llm.gateway import Gateway


@pytest.fixture
def response_transport(monkeypatch):
    actual_client = httpx.AsyncClient

    def install(status, body):
        def make(*args, **kwargs):
            return actual_client(
                *args,
                transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body)),
                **kwargs,
            )

        monkeypatch.setattr(gateway_module.httpx, "AsyncClient", make)

    return install


@pytest.fixture
def config():
    return {
        "id": "provider",
        "preset": "custom",
        "base_url": "http://provider.invalid",
        "model": "configured-model",
        "api_key": "private-test-key",
        "supports_json": False,
    }


@pytest.mark.asyncio
async def test_unsupported_provider_parameter_is_reported_without_raw_payload(
    response_transport, config
):
    response_transport(
        400,
        {
            "error": {
                "code": "unsupported_parameter",
                "param": "temperature",
                "message": "private-test-key private candidate answer must never be returned",
            }
        },
    )
    with pytest.raises(AppError) as caught:
        await Gateway().json(config, "reporter", {"synthetic": True}, max_attempts=1)
    error = caught.value
    assert error.code == "MODEL_API_ERROR"
    assert error.details["provider_status"] == 400
    assert error.details["provider_code"] == "unsupported_parameter"
    assert error.details["parameter"] == "temperature"
    assert "temperature" in error.message
    assert "private-test-key" not in error.message
    assert "private candidate answer" not in json.dumps(error.details)


@pytest.mark.asyncio
async def test_untrusted_error_code_and_parameter_are_not_public_metadata(
    response_transport, config
):
    response_transport(
        500,
        {
            "error": {
                "code": "private-test-key",
                "param": "candidate_answer_text",
                "message": "sensitive payload",
            }
        },
    )
    with pytest.raises(AppError) as caught:
        await Gateway().text(config, "reporter", {})
    assert caught.value.details == {"provider_status": 500}
    assert "private-test-key" not in caught.value.message
    assert "sensitive payload" not in caught.value.message


@pytest.mark.asyncio
async def test_stream_errors_share_safe_provider_code_and_parameter(response_transport, config):
    response_transport(
        422,
        {
            "error": {
                "code": "unsupported_parameter",
                "param": "stream_options",
                "message": "invalid private-test-key",
            }
        },
    )
    with pytest.raises(AppError) as caught:
        _ = [text async for text in Gateway().stream(config, "interviewer", {})]
    assert caught.value.details["provider_status"] == 422
    assert caught.value.details["provider_code"] == "unsupported_parameter"
    assert caught.value.details["parameter"] == "stream_options"
    assert "private-test-key" not in caught.value.message


@pytest.mark.asyncio
async def test_reasoning_only_cut_at_length_returns_actionable_output_limit(
    response_transport, config
):
    response_transport(
        502,
        {
            "error": {
                "type": "api_error",
                "message": "WorkBuddy: an empty reply (the model answered nothing; try again) — cut at its length, the whole output spent on reasoning (the request's limit was 3500 tokens: raise max_tokens in the agent, or ask for less reasoning). private-test-key",
            }
        },
    )
    with pytest.raises(AppError) as caught:
        await Gateway().json(config, "reporter", {}, max_attempts=1)
    assert caught.value.code == "MODEL_OUTPUT_LIMIT"
    assert caught.value.details["retryable"] is False
    assert caught.value.details["reason_code"] == "reasoning_budget_exhausted"
    assert "private-test-key" not in caught.value.message
    assert "预算" in caught.value.message


@pytest.mark.asyncio
async def test_configured_task_output_budgets_are_sent_and_reserved(
    response_transport, config, monkeypatch
):
    from app.core.config import settings

    actual_client = httpx.AsyncClient
    calls = []

    def provider(request):
        payload = json.loads(request.content)
        calls.append(payload)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok":true}'}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 200},
            },
        )

    monkeypatch.setattr(
        gateway_module.httpx,
        "AsyncClient",
        lambda *args, **kwargs: actual_client(
            *args, transport=httpx.MockTransport(provider), **kwargs
        ),
    )
    monkeypatch.setattr(settings, "reporter_max_tokens", 9000)
    monkeypatch.setattr(settings, "judge_max_tokens", 5000)
    monkeypatch.setattr(settings, "planner_max_tokens", 12000)
    gateway = Gateway()
    assert await gateway.json(config, "reporter", {}) == {"ok": True}
    assert await gateway.json(config, "judge", {}) == {"ok": True}
    assert await gateway.json(config, "planner", {}) == {"ok": True}
    assert [call["max_tokens"] for call in calls] == [9000, 5000, 12000]
    assert gateway.used_tokens == 900


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ['{"topics":[', None])
async def test_truncated_planner_output_records_actual_usage_and_names_budget(
    response_transport, config, content
):
    response_transport(
        200,
        {
            "choices": [{"message": {"content": content}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 6000, "completion_tokens": 5500},
        },
    )
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await gateway.json(config, "planner", {}, max_attempts=1)
    assert caught.value.code == "MODEL_OUTPUT_LIMIT"
    assert "PLANNER_MAX_TOKENS" in caught.value.message
    assert gateway.used_tokens == 11500
    assert gateway.calls[0]["estimated"] is False


@pytest.mark.asyncio
async def test_failed_reasoning_call_keeps_full_configured_output_reservation(
    response_transport, config, monkeypatch
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "reporter_max_tokens", 8192)
    response_transport(
        502,
        {
            "error": {
                "message": "empty reply: whole output spent on reasoning, cut at length; raise max_tokens"
            }
        },
    )
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await gateway.json(config, "reporter", {}, max_attempts=1)
    assert caught.value.code == "MODEL_OUTPUT_LIMIT"
    assert gateway.calls[0]["output_tokens"] == 8192
    assert gateway.calls[0]["estimated"] is True


@pytest.mark.asyncio
async def test_judge_reasoning_limit_reports_the_judge_budget_setting(response_transport, config):
    response_transport(
        502,
        {
            "error": {
                "message": "empty reply, whole output spent on reasoning, cut at length; raise max_tokens"
            }
        },
    )
    with pytest.raises(AppError) as caught:
        await Gateway().json(config, "judge", {}, max_attempts=1)
    assert caught.value.code == "MODEL_OUTPUT_LIMIT"
    assert "JUDGE_MAX_TOKENS" in caught.value.message
    assert "REPORTER_MAX_TOKENS" not in caught.value.message
    assert "报告正文" not in caught.value.message
