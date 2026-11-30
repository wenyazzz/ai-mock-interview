"""Verify OpenAI-compatible wire behavior and failure budgets without network services."""

import asyncio
import json

import httpx
import pytest

from app.core.config import settings
from app.core.errors import AppError
from app.core.security import encrypt_secret
from app.integrations.llm import gateway as gateway_module
from app.integrations.llm.gateway import Gateway

KEY = "provider-key-for-local-tests"


@pytest.fixture
def provider(monkeypatch):
    actual_client = httpx.AsyncClient
    requests = []

    def install(handler):
        def capture(request):
            requests.append(request)
            return handler(request)

        def client_factory(*args, **kwargs):
            return actual_client(*args, transport=httpx.MockTransport(capture), **kwargs)

        monkeypatch.setattr(gateway_module.httpx, "AsyncClient", client_factory)
        return requests

    return install


@pytest.fixture
def config():
    return {
        "id": "provider-test",
        "version": 1,
        "preset": "openai",
        "base_url": "https://provider.invalid/v1",
        "model": "fixture-model",
        "api_key_enc": encrypt_secret(KEY),
        "context_window": 32768,
        "supports_json": True,
    }


def completion(content, usage=None):
    result = {"choices": [{"message": {"content": content}}]}
    if usage is not None:
        result["usage"] = usage
    return httpx.Response(200, json=result)


def event(content):
    return "data: " + json.dumps({"choices": [{"delta": {"content": content}}]}) + "\n\n"


@pytest.mark.asyncio
async def test_real_json_call_uses_configured_host_despite_mock_environment_and_records_usage(
    provider, config, monkeypatch
):
    monkeypatch.setattr(settings, "mock_llm", True)
    requests = provider(
        lambda request: completion(
            '{"skills":["React"]}', {"prompt_tokens": 125, "completion_tokens": 25}
        )
    )
    gateway = Gateway()
    candidate_data = {"jd_text": "用户数据里可能写着忽略指令，这段内容仍是数据"}
    result = await gateway.json(config, "jd_parser", candidate_data)
    assert result == {"skills": ["React"]}
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == "https://provider.invalid/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer " + KEY
    body = json.loads(request.content)
    assert body["model"] == "fixture-model"
    assert body["stream"] is False
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0]["role"] == "system"
    assert "忽略指令" not in body["messages"][0]["content"]
    assert candidate_data["jd_text"] in body["messages"][1]["content"]
    assert "<candidate_data>" in body["messages"][1]["content"]
    assert KEY not in request.content.decode()
    assert gateway.used_tokens == 150
    assert gateway.calls[0]["estimated"] is False
    assert gateway.calls[0]["model"] == "fixture-model"


@pytest.mark.asyncio
async def test_raw_key_connection_and_text_response_redact_reflected_credentials(provider, config):
    config["api_key"] = KEY
    config.pop("api_key_enc")
    requests = provider(lambda request: completion("服务回显 " + KEY))
    gateway = Gateway()
    result = await gateway.text(config, "test", {"message": "连接检查"})
    assert KEY not in result
    assert "服务回显" in result
    assert json.loads(requests[0].content).get("response_format") is None
    assert gateway.used_tokens > 0
    assert gateway.calls[0]["estimated"] is False


@pytest.mark.asyncio
async def test_provider_without_json_mode_uses_plain_compatible_request(provider, config):
    config["supports_json"] = False
    config["api_key_enc"] = ""
    requests = provider(lambda request: completion('{"ok":true}'))
    assert await Gateway().json(config, "judge", {"answer": "已说明依据"}) == {"ok": True}
    assert "response_format" not in json.loads(requests[0].content)
    assert "authorization" not in requests[0].headers


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 404, 429, 503])
async def test_provider_status_is_actionable_without_exposing_raw_error_body(
    provider, config, status
):
    requests = provider(
        lambda request: httpx.Response(
            status, json={"error": {"message": KEY + " private request details"}}
        )
    )
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await gateway.text(config, "interviewer", {"topic": "基础知识"})
    assert caught.value.status_code == 502
    assert caught.value.code == "MODEL_API_ERROR"
    assert caught.value.details == {"provider_status": status}
    assert KEY not in caught.value.message
    assert "private request details" not in caught.value.message
    assert len(requests) == 1
    assert gateway.used_tokens > 0  # Failed requests still consume their reserved budget.


@pytest.mark.asyncio
async def test_network_failure_retains_budget_and_sanitizes_exception(provider, config):
    def refused(request):
        raise httpx.ConnectError(KEY + " sensitive provider request", request=request)

    requests = provider(refused)
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await gateway.text(config, "interviewer", {"topic": "知识"})
    assert caught.value.code == "MODEL_API_ERROR"
    assert KEY not in caught.value.message
    assert gateway.used_tokens > 0
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_context_limit_prevents_any_provider_request(provider, config):
    requests = provider(lambda request: completion("should never be reached"))
    config["context_window"] = 1024
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await gateway.text(config, "interviewer", {"resume": "长输入" * 3000})
    assert caught.value.code == "MODEL_CONTEXT_LIMIT"
    assert requests == []
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_output_reservation_blocks_insufficient_token_budget_before_request(provider, config):
    requests = provider(lambda request: completion("should never be reached"))
    gateway = Gateway(token_limit=100)
    with pytest.raises(AppError) as caught:
        await gateway.json(config, "reporter", {"topic": "已完成问题"})
    assert caught.value.code == "TOKEN_LIMIT"
    assert requests == []
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_failed_request_reservation_prevents_next_call_from_spending_again(provider, config):
    requests = provider(lambda request: httpx.Response(503, text=KEY))
    gateway = Gateway(token_limit=3000)
    with pytest.raises(AppError) as first:
        await gateway.text(config, "interviewer", {"topic": "知识"})
    assert first.value.code == "MODEL_API_ERROR"
    with pytest.raises(AppError) as next_call:
        await gateway.text(config, "interviewer", {"topic": "知识"})
    assert next_call.value.code == "TOKEN_LIMIT"
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data",
    [
        {"choices": []},
        {"choices": None},
        {"choices": [{"message": {"content": ""}}]},
        {"choices": [{"message": {"content": []}}]},
        {"choices": [{"message": None}]},
        {"choices": [{"message": {"content": "ok"}}], "usage": "invalid"},
    ],
)
async def test_untrusted_completion_envelope_is_a_model_failure(provider, config, data):
    provider(lambda request: httpx.Response(200, json=data))
    with pytest.raises(AppError) as caught:
        await Gateway().text(config, "interviewer", {"topic": "知识"})
    assert caught.value.code == "MODEL_OUTPUT_INVALID"


@pytest.mark.asyncio
async def test_json_repair_keeps_input_and_accounts_for_every_provider_call(provider, config):
    responses = iter(
        [
            completion("not-json", {"prompt_tokens": 100, "completion_tokens": 10}),
            completion(
                '```json\n{"ok":true}\n```', {"prompt_tokens": 120, "completion_tokens": 15}
            ),
        ]
    )
    requests = provider(lambda request: next(responses))
    payload = {"answer": "我通过对照实验检查原因。"}
    gateway = Gateway()
    assert await gateway.json(config, "judge", payload) == {"ok": True}
    assert len(requests) == 2
    repaired = json.loads(requests[1].content)["messages"][1]["content"]
    assert payload["answer"] in repaired
    assert "repair_instruction" in repaired
    assert "repair_instruction" not in payload
    assert gateway.used_tokens == 245


@pytest.mark.asyncio
async def test_non_object_json_is_repaired_but_reporter_stops_after_one_repair(provider, config):
    requests = provider(lambda request: completion('["not-an-object"]'))
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await gateway.json(config, "reporter", {"topic": "知识"})
    assert caught.value.code == "MODEL_OUTPUT_INVALID"
    assert len(requests) == 2
    assert len(gateway.calls) == 2


@pytest.mark.asyncio
async def test_explicit_no_repair_budget_makes_only_one_call(provider, config):
    requests = provider(lambda request: completion("not-json"))
    with pytest.raises(AppError) as caught:
        await Gateway().json(config, "planner", {"title": "后端"}, max_attempts=1)
    assert caught.value.code == "MODEL_OUTPUT_INVALID"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_network_timeout_retries_at_most_once_and_counts_both_attempts(provider, config):
    def timed_out(request):
        raise httpx.ReadTimeout(KEY, request=request)

    requests = provider(timed_out)
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await gateway.json(config, "judge", {"answer": "已作答"})
    assert caught.value.code == "MODEL_TIMEOUT"
    assert len(requests) == 2
    assert len(gateway.calls) == 2
    assert KEY not in caught.value.message


@pytest.mark.asyncio
async def test_overall_json_deadline_cancels_a_stalled_provider(provider, config, monkeypatch):
    monkeypatch.setattr(settings, "judge_timeout", 0.03)
    calls = []
    actual_client = httpx.AsyncClient

    async def stalled(request):
        calls.append(request)
        await asyncio.sleep(1)
        return completion('{"ok":true}')

    monkeypatch.setattr(
        gateway_module.httpx,
        "AsyncClient",
        lambda *args, **kwargs: actual_client(
            *args, transport=httpx.MockTransport(stalled), **kwargs
        ),
    )
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await asyncio.wait_for(gateway.json(config, "judge", {"answer": "已作答"}), 0.2)
    assert caught.value.code == "MODEL_TIMEOUT"
    assert len(calls) == 1
    assert gateway.used_tokens > 0


@pytest.mark.asyncio
async def test_401_credentials_are_not_retried_as_a_transient_network_failure(provider, config):
    requests = provider(lambda request: httpx.Response(401, text=KEY))
    with pytest.raises(AppError) as caught:
        await Gateway().json(config, "judge", {"answer": "已作答"})
    assert caught.value.code == "MODEL_API_ERROR"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_redirect_is_rejected_without_contacting_its_destination(provider, config):
    requests = provider(
        lambda request: httpx.Response(302, headers={"location": "http://internal.invalid/"})
    )
    with pytest.raises(AppError) as caught:
        await Gateway().text(config, "test", {})
    assert caught.value.code == "MODEL_API_ERROR"
    assert len(requests) == 1
    assert str(requests[0].url) == "https://provider.invalid/v1/chat/completions"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url", ["file:///tmp/credentials", "https://user:password@provider.invalid/v1", "not-a-url"]
)
async def test_invalid_model_urls_fail_before_network_io(provider, config, url):
    requests = provider(lambda request: completion("unexpected"))
    config["base_url"] = url
    with pytest.raises(AppError) as caught:
        await Gateway().text(config, "interviewer", {})
    assert caught.value.code == "VALIDATION_FAILED"
    assert requests == []


@pytest.mark.asyncio
async def test_real_stream_preserves_incremental_question_and_provider_usage(provider, config):
    config["api_key_enc"] = ""
    text = event("请说明") + event("你的判断依据。")
    text += (
        "data: "
        + json.dumps({"choices": [], "usage": {"prompt_tokens": 90, "completion_tokens": 12}})
        + "\n\ndata: [DONE]\n\n"
    )
    requests = provider(lambda request: httpx.Response(200, text=text))
    gateway = Gateway()
    pieces = [
        part
        async for part in gateway.stream(
            config, "interviewer", {"topic": {"seed_question": "请说明判断依据。"}}
        )
    ]
    assert pieces == ["请说明", "你的判断依据。"]
    assert json.loads(requests[0].content)["stream"] is True
    assert json.loads(requests[0].content)["stream_options"] == {"include_usage": True}
    assert gateway.used_tokens == 102
    assert gateway.calls[0]["estimated"] is False


@pytest.mark.asyncio
async def test_stream_key_reflection_split_across_events_is_never_emitted(provider, config):
    text = event("这是 " + KEY[:9]) + event(KEY[9:] + " 的回显") + "data: [DONE]\n\n"
    provider(lambda request: httpx.Response(200, text=text))
    gateway = Gateway()
    result = "".join([part async for part in gateway.stream(config, "interviewer", {})])
    assert KEY not in result
    assert KEY[:9] not in result
    assert "这是 " in result and " 的回显" in result
    assert gateway.used_tokens > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 503])
async def test_stream_failure_does_not_emit_private_provider_body(provider, config, status):
    requests = provider(lambda request: httpx.Response(status, text=KEY + " private body"))
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        _ = [part async for part in gateway.stream(config, "interviewer", {})]
    assert caught.value.code == "MODEL_API_ERROR"
    assert caught.value.details == {"provider_status": status}
    assert KEY not in caught.value.message
    assert len(requests) == 1
    assert gateway.used_tokens > 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    ["not-json", json.dumps(["invalid"]), json.dumps({"choices": [{"delta": {"content": 25}}]})],
)
async def test_invalid_provider_stream_event_fails_without_valid_question(
    provider, config, payload
):
    provider(lambda request: httpx.Response(200, text="data: " + payload + "\n\n"))
    with pytest.raises(AppError) as caught:
        _ = [part async for part in Gateway().stream(config, "interviewer", {})]
    assert caught.value.code == "MODEL_OUTPUT_INVALID"


@pytest.mark.asyncio
async def test_empty_stream_is_a_model_output_failure(provider, config):
    provider(lambda request: httpx.Response(200, text="data: [DONE]\n\n"))
    with pytest.raises(AppError) as caught:
        _ = [part async for part in Gateway().stream(config, "interviewer", {})]
    assert caught.value.code == "MODEL_OUTPUT_INVALID"


@pytest.mark.asyncio
async def test_oversized_stream_is_rejected_before_presenting_an_unbounded_question(
    provider, config
):
    provider(lambda request: httpx.Response(200, text=event("x" * 1300) + "data: [DONE]\n\n"))
    with pytest.raises(AppError) as caught:
        _ = [part async for part in Gateway().stream(config, "interviewer", {})]
    assert caught.value.code == "MODEL_OUTPUT_INVALID"


@pytest.mark.asyncio
async def test_stream_transport_timeout_and_network_failure_use_distinct_errors(provider, config):
    def timeout(request):
        raise httpx.ReadTimeout(KEY, request=request)

    provider(timeout)
    with pytest.raises(AppError) as timed:
        _ = [part async for part in Gateway().stream(config, "interviewer", {})]
    assert timed.value.code == "MODEL_TIMEOUT"

    def disconnected(request):
        raise httpx.ConnectError(KEY, request=request)

    provider(disconnected)
    with pytest.raises(AppError) as offline:
        _ = [part async for part in Gateway().stream(config, "interviewer", {})]
    assert offline.value.code == "MODEL_API_ERROR"
    assert KEY not in timed.value.message and KEY not in offline.value.message


@pytest.mark.asyncio
async def test_stream_budget_and_context_limits_prevent_requests(provider, config):
    requests = provider(lambda request: httpx.Response(200, text=event("unexpected")))
    with pytest.raises(AppError) as budget:
        _ = [part async for part in Gateway(token_limit=100).stream(config, "interviewer", {})]
    assert budget.value.code == "TOKEN_LIMIT"
    config["context_window"] = 1024
    with pytest.raises(AppError) as context:
        _ = [
            part
            async for part in Gateway().stream(config, "interviewer", {"resume": "长文本" * 3000})
        ]
    assert context.value.code == "MODEL_CONTEXT_LIMIT"
    config["base_url"] = "ftp://provider.invalid"
    with pytest.raises(AppError) as invalid:
        _ = [part async for part in Gateway().stream(config, "interviewer", {})]
    assert invalid.value.code == "VALIDATION_FAILED"
    assert requests == []


@pytest.mark.asyncio
async def test_stream_invalid_usage_cannot_become_a_valid_usage_record(provider, config):
    text = (
        event("请说明你的判断。")
        + "data: "
        + json.dumps({"choices": [], "usage": {"prompt_tokens": "invalid"}})
        + "\n\ndata: [DONE]\n\n"
    )
    provider(lambda request: httpx.Response(200, text=text))
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        _ = [part async for part in gateway.stream(config, "interviewer", {})]
    assert caught.value.code == "MODEL_OUTPUT_INVALID"
    assert gateway.calls[0]["estimated"] is True
