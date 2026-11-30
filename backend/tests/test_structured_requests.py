"""Structured requests must instruct JSON output for every task and provider mode."""

import json

import httpx
import pytest

from app.integrations.llm.gateway import SYSTEM, Gateway

STRUCTURED_TASKS = tuple(
    task for task in SYSTEM if task not in {"clarifier", "interviewer", "test"}
)


@pytest.mark.asyncio
@pytest.mark.parametrize("task", STRUCTURED_TASKS)
@pytest.mark.parametrize("supports_response_format", [True, False], ids=["json-mode", "plain-mode"])
async def test_structured_tasks_request_json_without_losing_task_instructions(
    monkeypatch, task, supports_response_format
):
    requests = []
    expected = {"provider_received_json_instruction": True}

    def provider(request):
        body = json.loads(request.content)
        requests.append(body)
        messages = "\n".join(message["content"] for message in body["messages"])
        if body.get("response_format") == {"type": "json_object"} and "json" not in messages.lower():
            return httpx.Response(
                400,
                json={"error": {
                    "type": "invalid_request_error",
                    "message": "messages must contain the word json when response_format is json_object",
                }},
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(expected)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    config = {
        "preset": "openai",
        "base_url": "https://provider.invalid/v1",
        "model": "structured-fixture",
        "supports_json": True,
        "supports_response_format": supports_response_format,
    }

    # Candidate data intentionally contains no JSON keyword: format instructions belong
    # to the trusted system prompt and must not depend on a candidate's answer.
    result = await Gateway().json(config, task, {"answer": "我已说明项目中的职责。"}, max_attempts=1)

    assert result == expected
    assert len(requests) == 1
    body = requests[0]
    system_prompt = "\n".join(
        message["content"] for message in body["messages"] if message["role"] == "system"
    )
    assert SYSTEM[task] in system_prompt, "The task's schema and behavioral rules must be preserved"
    assert "json" in system_prompt.lower(), "Every structured task must explicitly request JSON"
    if supports_response_format:
        assert body["response_format"] == {"type": "json_object"}
    else:
        assert "response_format" not in body
