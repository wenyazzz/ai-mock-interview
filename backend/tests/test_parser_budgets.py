"""Reasoning parsers need explicit bounded output and enough time to produce structured data."""

import asyncio
import json

import httpx
import pytest

from app.core.config import settings
from app.core.errors import AppError
from app.integrations.llm import gateway as gateway_module
from app.integrations.llm.gateway import Gateway
from app.modules.resumes.schemas import ParsedResume


@pytest.fixture
def config():
    return {
        "id": "parser",
        "preset": "custom",
        "base_url": "http://parser.invalid",
        "model": "reasoning-parser",
        "supports_json": False,
    }


@pytest.fixture
def wire(monkeypatch):
    client = httpx.AsyncClient

    def install(handler):
        requests = []

        async def invoke(request):
            requests.append(request)
            result = handler(request)
            return await result if asyncio.iscoroutine(result) else result

        monkeypatch.setattr(
            gateway_module.httpx,
            "AsyncClient",
            lambda *args, **kwargs: client(*args, transport=httpx.MockTransport(invoke), **kwargs),
        )
        return requests

    return install


@pytest.mark.asyncio
async def test_resume_and_jd_output_budgets_are_independently_configurable(
    wire, config, monkeypatch
):
    monkeypatch.setattr(settings, "resume_parser_max_tokens", 8192)
    monkeypatch.setattr(settings, "jd_parser_max_tokens", 4096)
    requests = wire(
        lambda request: httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"education":[],"internships":[],"projects":[],"skills":["Python"]}'
                        }
                    }
                ],
                "usage": {"prompt_tokens": 200, "completion_tokens": 3500},
            },
        )
    )
    gateway = Gateway()
    result = await gateway.json(
        config, "resume_parser", {"text": "Synthetic resume contains Python."}
    )
    assert ParsedResume.model_validate(result).skills == ["Python"]
    await gateway.json(config, "jd_parser", {"jd_text": "Synthetic JD."})
    assert [json.loads(request.content)["max_tokens"] for request in requests] == [8192, 4096]
    assert gateway.used_tokens == 7400
    assert all("response_format" not in json.loads(request.content) for request in requests)


@pytest.mark.asyncio
async def test_parser_deadline_allows_reasoning_to_finish_but_still_bounds_stalled_model(
    wire, config, monkeypatch
):
    monkeypatch.setattr(settings, "parser_timeout", 0.2)

    async def slow_success(request):
        await asyncio.sleep(0.04)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"skills":["Python"]}'}}]}
        )

    requests = wire(slow_success)
    assert await Gateway().json(config, "resume_parser", {"text": "Synthetic"}) == {
        "skills": ["Python"]
    }
    assert len(requests) == 1
    monkeypatch.setattr(settings, "parser_timeout", 0.02)

    async def stalled(request):
        await asyncio.sleep(1)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    requests = wire(stalled)
    with pytest.raises(AppError) as caught:
        await asyncio.wait_for(Gateway().json(config, "resume_parser", {"text": "Synthetic"}), 0.15)
    assert caught.value.code == "MODEL_TIMEOUT"
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "task,setting",
    [("resume_parser", "RESUME_PARSER_MAX_TOKENS"), ("jd_parser", "JD_PARSER_MAX_TOKENS")],
)
async def test_parser_reasoning_exhaustion_names_the_correct_budget_without_retry(
    wire, config, task, setting
):
    requests = wire(
        lambda request: httpx.Response(
            502,
            json={
                "error": {
                    "message": "empty reply; whole output spent on reasoning; cut at length; raise max_tokens"
                }
            },
        )
    )
    gateway = Gateway()
    with pytest.raises(AppError) as caught:
        await gateway.json(config, task, {"text": "Synthetic"})
    assert caught.value.code == "MODEL_OUTPUT_LIMIT"
    assert setting in caught.value.message
    assert "REPORTER_MAX_TOKENS" not in caught.value.message
    assert len(requests) == 1
    assert gateway.calls[0]["output_tokens"] == getattr(settings, task + "_max_tokens")


@pytest.mark.asyncio
async def test_large_parser_output_reservation_is_enforced_before_any_request(
    wire, config, monkeypatch
):
    monkeypatch.setattr(settings, "resume_parser_max_tokens", 8192)
    requests = wire(lambda request: httpx.Response(200, json={}))
    with pytest.raises(AppError) as caught:
        await Gateway(token_limit=8000).json(config, "resume_parser", {"text": "Synthetic"})
    assert caught.value.code == "TOKEN_LIMIT"
    assert requests == []
