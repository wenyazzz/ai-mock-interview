"""Planner schema failures must be repairable without exposing model output."""

import copy
import json

import pytest
from pydantic import ValidationError
from test_interview_flow import answer, create_ready, event_of, send
from test_interview_flow import client as flow_client

from app.core.database import async_session
from app.integrations.llm.gateway import Gateway
from app.model_registry import Interview
from app.modules.interviews.domain.rules import build_plan
from app.modules.interviews.domain.schemas import Outline, outline_validation_feedback
from app.modules.interviews.service import prepare_interview

client = flow_client

PRIVATE_MARKER = "不得出现在修复提示中的测试原文"
OVERLONG_QUESTION = PRIVATE_MARKER + "长" * (61 - len(PRIVATE_MARKER))
FIELD_PATHS = (
    "topics.0.probe_points.0.fallback_question",
    "topics[0].probe_points[0].fallback_question",
)


async def reset_preparation(iid):
    async with async_session() as db:
        interview = await db.get(Interview, iid)
        interview.status = "preparing"
        interview.resource_version += 1
        await db.commit()


async def stored_usage(iid):
    async with async_session() as db:
        interview = await db.get(Interview, iid)
        return copy.deepcopy(interview.usage)


def invalid_plan(payload):
    plan = copy.deepcopy(payload["schema_example"])
    plan["topics"][0]["probe_points"][0]["fallback_question"] = OVERLONG_QUESTION
    # This response is valid JSON; the failure is a field constraint, not JSON syntax.
    return json.loads(json.dumps(plan, ensure_ascii=False))


def repair_text(payload):
    error = payload.get("validation_error", "")
    return error if isinstance(error, str) else json.dumps(error, ensure_ascii=False)


def assert_no_raw_input(text):
    assert PRIVATE_MARKER not in text
    assert OVERLONG_QUESTION not in text
    assert "input_value" not in text
    assert "input_type" not in text
    assert '"input":' not in text
    assert "'input':" not in text


def test_planner_repairs_valid_json_using_precise_field_feedback(client, monkeypatch):
    iid = create_ready(client)
    payloads = []
    original_json = Gateway.json

    async def repairable_output(self, config, task, payload, **options):
        if task != "planner":
            return await original_json(self, config, task, payload, **options)
        payloads.append(copy.deepcopy(payload))
        feedback = repair_text(payload)
        if len(payloads) > 1 and any(path in feedback for path in FIELD_PATHS) and "60" in feedback:
            return copy.deepcopy(payload["schema_example"])
        return invalid_plan(payload)

    monkeypatch.setattr(Gateway, "json", repairable_output)
    client.portal.call(reset_preparation, iid)
    client.portal.call(prepare_interview, iid)

    result = client.get(f"/api/v1/interviews/{iid}").json()
    assert result["status"] == "ready", result.get("error_message")
    assert len(payloads) == 2
    feedback = repair_text(payloads[1])
    assert any(path in feedback for path in FIELD_PATHS)
    assert "60" in feedback
    assert_no_raw_input(feedback)
    diagnostics = client.portal.call(stored_usage, iid).get("planner_validation_errors")
    assert diagnostics and len(diagnostics) == 1
    assert diagnostics[0] == {"attempt": 1, "detail": feedback}
    assert_no_raw_input(json.dumps(diagnostics, ensure_ascii=False))

    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        opening = event_of(socket, "question.done")
        answer(socket, opening, "我在课程项目中负责后端接口，并写了测试验证结果。")
        generated = event_of(socket, "question.done")
        assert generated["turn_id"] != opening["turn_id"]

    usage_after_question = client.portal.call(stored_usage, iid)
    assert usage_after_question.get("planner_validation_errors") == diagnostics


def test_outline_feedback_redacts_untrusted_dictionary_keys():
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["Python"])
    private_key = PRIVATE_MARKER + "_private_dictionary_key"
    plan["assessment_plan"]["min_evidence_topics"][private_key] = OVERLONG_QUESTION

    with pytest.raises(ValidationError) as caught:
        Outline.model_validate(plan)

    message, feedback = outline_validation_feedback(caught.value)
    assert "assessment_plan.min_evidence_topics.*" in feedback
    assert "int_parsing" in feedback
    # The persisted diagnostic stores this same sanitized feedback as its detail.
    for text in (message, feedback, json.dumps({"detail": feedback}, ensure_ascii=False)):
        assert private_key not in text
        assert_no_raw_input(text)


def test_invalid_outline_stops_after_three_attempts_with_safe_accurate_error(client, monkeypatch):
    iid = create_ready(client)
    payloads = []

    async def invalid_output(self, config, task, payload, **options):
        assert task == "planner"
        payloads.append(copy.deepcopy(payload))
        return invalid_plan(payload)

    monkeypatch.setattr(Gateway, "json", invalid_output)
    client.portal.call(reset_preparation, iid)
    client.portal.call(prepare_interview, iid)

    result = client.get(f"/api/v1/interviews/{iid}").json()
    assert result["status"] == "failed"
    assert len(payloads) == 3
    message = result["error_message"]
    assert message and "大纲" in message
    assert "请更换支持结构化输出的模型" not in message
    assert "不支持结构化" not in message
    assert_no_raw_input(message)
    for payload in payloads[1:]:
        assert_no_raw_input(repair_text(payload))


def test_planner_receives_complete_output_schema_alongside_example(client, monkeypatch):
    iid = create_ready(client)
    payloads = []

    async def valid_output(self, config, task, payload, **options):
        assert task == "planner"
        payloads.append(copy.deepcopy(payload))
        return copy.deepcopy(payload["schema_example"])

    monkeypatch.setattr(Gateway, "json", valid_output)
    client.portal.call(reset_preparation, iid)
    client.portal.call(prepare_interview, iid)

    result = client.get(f"/api/v1/interviews/{iid}").json()
    assert result["status"] == "ready", result.get("error_message")
    assert len(payloads) == 1
    payload = payloads[0]
    assert payload.get("output_schema") == Outline.model_json_schema()
    assert Outline.model_validate(payload["schema_example"]).topics
