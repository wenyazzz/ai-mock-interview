import json

import httpx
import pytest

from app.core.config import settings
from app.core.errors import AppError
from app.integrations.llm.gateway import Gateway


@pytest.mark.asyncio
async def test_gateway_reads_real_sse_and_tracks_usage(monkeypatch):
    settings.mock_llm = True
    observed = {}

    def provider(request):
        observed.update(json.loads(request.content))
        events = [
            {"choices": [{"delta": {"content": "请说明"}}]},
            {"choices": [{"delta": {"content": "你的方案？"}}]},
            {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 8}},
        ]
        content = (
            "\n\n".join("data: " + json.dumps(e, ensure_ascii=False) for e in events)
            + "\n\ndata: [DONE]\n\n"
        )
        return httpx.Response(
            200, content=content.encode(), headers={"content-type": "text/event-stream"}
        )

    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    gateway = Gateway()
    parts = [
        part
        async for part in gateway.stream(
            {"preset": "openai", "base_url": "https://model.local/v1", "model": "candidate-model"},
            "interviewer",
            {"action": "question"},
        )
    ]
    assert observed["stream"] is True
    assert parts == ["请说明", "你的方案？"]
    assert gateway.used_tokens == 28
    assert gateway.calls[0]["task"] == "interviewer"


@pytest.mark.asyncio
@pytest.mark.parametrize("api_key", ["", "stream-test-key"])
async def test_stream_accepts_null_content_around_question_without_emitting_reasoning(
    monkeypatch, api_key
):
    events = [
        {"choices": [{"delta": {"role": "assistant", "content": None}}]},
        {"choices": [{"delta": {"reasoning_content": "内部推理，不应展示", "content": None}}]},
        {"choices": [{"delta": {"content": "这个项目"}}]},
        {"choices": [{"delta": {"content": "主要解决什么问题？"}}]},
        {"choices": [{"delta": {"content": None}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 32}},
    ]
    content = "".join("data: " + json.dumps(event) + "\n\n" for event in events)
    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, text=content + "data: [DONE]\n\n")
            ),
            **kwargs,
        ),
    )
    gateway = Gateway()
    question = "".join(
        [
            part
            async for part in gateway.stream(
                {"base_url": "https://model.local/v1", "model": "reasoning-model", "api_key": api_key},
                "interviewer",
                {"action": "question"},
            )
        ]
    )
    assert question == "这个项目主要解决什么问题？"
    assert gateway.used_tokens == 132
    assert gateway.calls[0]["estimated"] is False


@pytest.mark.asyncio
async def test_reasoning_only_stream_does_not_count_as_a_question(monkeypatch):
    event = {"choices": [{"delta": {"reasoning_content": "内部推理", "content": None}}]}
    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, text="data: " + json.dumps(event) + "\n\ndata: [DONE]\n\n"
                )
            ),
            **kwargs,
        ),
    )
    emitted = []
    with pytest.raises(AppError) as caught:
        async for part in Gateway().stream(
            {"base_url": "https://model.local/v1", "model": "reasoning-model"}, "interviewer", {}
        ):
            emitted.append(part)
    assert emitted == []
    assert caught.value.code == "MODEL_OUTPUT_INVALID"
    assert caught.value.message == "模型没有返回有效问题"


@pytest.mark.asyncio
async def test_stream_key_split_between_events_is_never_exposed(monkeypatch):
    key = "{{SECRET_xq1v4hb9}}"

    def provider(request):
        parts = ["你好，", key[: len(key) // 2], key[len(key) // 2 :] + "。"]
        body = (
            "\n\n".join(
                "data: " + json.dumps({"choices": [{"delta": {"content": text}}]}) for text in parts
            )
            + "\n\ndata: [DONE]\n\n"
        )
        return httpx.Response(
            200, content=body.encode(), headers={"content-type": "text/event-stream"}
        )

    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    output = "".join(
        [
            text
            async for text in Gateway().stream(
                {
                    "preset": "openai",
                    "base_url": "https://model.local/v1",
                    "model": "m",
                    "api_key": key,
                },
                "interviewer",
                {},
            )
        ]
    )
    assert key not in output
    assert "***" in output


@pytest.mark.asyncio
async def test_successful_json_probe_without_response_format_is_respected_by_real_gateway(
    monkeypatch,
):
    from app.model_registry import ModelConfig
    from app.modules.interviews.service import config_snapshot
    from app.modules.model_config.service import _probe

    calls = []

    def provider(request):
        body = json.loads(request.content)
        calls.append(body)
        if "response_format" in body:
            return httpx.Response(
                400, json={"error": {"message": "response_format is not supported"}}
            )
        if body.get("stream"):
            event = {"choices": [{"delta": {"content": '{"ok":true}'}}]}
            return httpx.Response(
                200,
                content=("data: " + json.dumps(event) + "\n\ndata: [DONE]\n\n").encode(),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok":true}'}}]})

    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    result = await _probe(
        {
            "preset": "custom",
            "base_url": "https://model.local/v1",
            "model": "json-model",
            "api_key": "",
        }
    )
    assert result["ok"] and result["supports_json"] and not result["supports_response_format"]
    row = ModelConfig(
        id="provider-id",
        name="兼容服务",
        preset="custom",
        base_url="https://model.local/v1",
        api_key_enc="",
        model="json-model",
        context_window=None,
        version=1,
        supports_json=True,
        last_test=result,
    )
    config = config_snapshot(row)
    answer = await Gateway().json(config, "judge", {"answer": "简短说明"}, max_attempts=1)
    assert answer["ok"] is True
    assert "response_format" not in calls[-1]


@pytest.mark.asyncio
async def test_interviewer_budget_is_configurable_for_text_and_stream(monkeypatch):
    monkeypatch.setattr(settings, "interviewer_max_tokens", 2048)
    calls = []

    def provider(request):
        body = json.loads(request.content)
        calls.append(body)
        if body["stream"]:
            events = [
                {"choices": [{"delta": {"content": "这个项目主要解决什么问题？"}}]},
                {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 12}},
            ]
            return httpx.Response(
                200,
                content=(
                    "\n\n".join("data: " + json.dumps(event) for event in events)
                    + "\n\ndata: [DONE]\n\n"
                ).encode(),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "这个项目主要解决什么问题？"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 12},
            },
        )

    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    config = {"preset": "custom", "base_url": "https://model.local/v1", "model": "reasoning"}
    gateway = Gateway()
    assert await gateway.text(config, "interviewer", {"action": "question"})
    monkeypatch.setattr(settings, "interviewer_max_tokens", 4096)
    question = "".join(
        [part async for part in gateway.stream(config, "interviewer", {"action": "question"})]
    )
    assert question == "这个项目主要解决什么问题？"
    assert [call["max_tokens"] for call in calls] == [2048, 4096]
    assert gateway.used_tokens == 224
    assert all(not call["estimated"] for call in gateway.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload,expected",
    [
        (
            {
                "action": "follow_up",
                "follow_up_focus": "追问个人贡献边界、替代方案与取舍依据",
                "fallback_question": "你当时具体负责哪个模块？",
                "topic": {
                    "probe_points": [{"fallback_question": "当时还考虑过哪种方案？"}]
                },
            },
            "你当时具体负责哪个模块？",
        ),
        (
            {
                "action": "follow_up",
                "follow_up_focus": "确认方案取舍",
                "topic": {
                    "probe_points": [
                        {"goal": "确认方案取舍", "fallback_question": "当时还考虑过哪种方案？"}
                    ]
                },
            },
            "当时还考虑过哪种方案？",
        ),
    ],
)
async def test_mock_interviewer_uses_answerable_fallback_instead_of_internal_goal(
    monkeypatch, payload, expected
):
    monkeypatch.setattr(settings, "mock_llm", True)
    config = {"preset": "mock", "model": "development-mock"}
    gateway = Gateway()
    assert await gateway.text(config, "interviewer", payload) == expected
    assert "".join([part async for part in gateway.stream(config, "interviewer", payload)]) == expected


@pytest.mark.asyncio
async def test_interviewer_reasoning_limit_names_its_configurable_budget(monkeypatch):
    from app.core.errors import AppError

    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    502,
                    json={
                        "error": {
                            "message": "empty reply, whole output spent on reasoning, cut at length; raise max_tokens"
                        }
                    },
                )
            ),
            **kwargs,
        ),
    )
    with pytest.raises(AppError) as caught:
        _ = [
            part
            async for part in Gateway().stream(
                {"preset": "custom", "base_url": "https://model.local/v1", "model": "reasoning"},
                "interviewer",
                {"action": "question"},
            )
        ]
    assert caught.value.code == "MODEL_OUTPUT_LIMIT"
    assert "INTERVIEWER_MAX_TOKENS" in caught.value.message
