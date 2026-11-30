"""Accumulated usage remains observable and never stops an application workflow."""

import copy
import json

import httpx
import pytest
from sqlalchemy import select
from test_evidence_versions import saved_interview

from app.core.errors import AppError
from app.core.security import utcnow, uuid7
from app.integrations.llm.gateway import SYSTEM, Gateway
from app.model_registry import Interview, InterviewTurn, Report
from app.modules.interviews import service as interviews
from app.modules.interviews.domain.rules import build_plan, completion_check, new_progress
from app.modules.reports.service import generate_report

CONFIG = {
    "id": "budget-provider", "preset": "custom", "model": "budget-model", "version": 1,
    "base_url": "https://budget-provider.invalid/v1", "api_key_enc": "",
    "supports_json": True,
}


@pytest.fixture
def wire(monkeypatch):
    actual_client = httpx.AsyncClient

    def install(handler):
        requests = []

        def capture(request):
            requests.append(request)
            return handler(request)

        monkeypatch.setattr(
            "app.integrations.llm.gateway.httpx.AsyncClient",
            lambda **kwargs: actual_client(transport=httpx.MockTransport(capture), **kwargs),
        )
        return requests

    return install


def json_completion(value, input_tokens=200000, output_tokens=100):
    return httpx.Response(200, json={
        "choices": [{"message": {"content": json.dumps(value, ensure_ascii=False)},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": input_tokens, "completion_tokens": output_tokens},
    })


def stream_completion(text, input_tokens=1200, output_tokens=20):
    events = [
        {"choices": [{"delta": {"content": text}}]},
        {"choices": [], "usage": {"prompt_tokens": input_tokens,
                                   "completion_tokens": output_tokens}},
    ]
    return httpx.Response(200, text="".join(
        "data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events
    ) + "data: [DONE]\n\n")


def request_data(request):
    body = json.loads(request.content)
    raw = body["messages"][1]["content"]
    payload = json.loads(raw.split("<candidate_data>\n", 1)[1].rsplit("\n</candidate_data>", 1)[0])
    return body, payload


async def test_default_gateway_continues_past_previous_accumulated_limit(wire):
    requests = wire(lambda request: json_completion({"ok": True}))
    gateway = Gateway()
    for _ in range(3):
        assert await gateway.json(CONFIG, "judge", {"answer": "Synthetic answer"}) == {"ok": True}
    assert gateway.token_limit is None
    assert len(requests) == 3
    assert gateway.used_tokens == 600300
    assert all(call["estimated"] is False for call in gateway.calls)


async def test_explicit_gateway_limit_is_still_available_for_isolated_callers(wire):
    requests = wire(lambda request: json_completion({"ok": True}))
    with pytest.raises(AppError) as caught:
        await Gateway(token_limit=100).json(CONFIG, "judge", {"answer": "Synthetic answer"})
    assert caught.value.code == "TOKEN_LIMIT"
    assert not requests


async def pending_interview(db, admin, *, used_tokens=301000, duration=15):
    plan = build_plan("general", duration, "standard", "后端开发工程师", ["Python", "SQL"])
    first = plan["topics"][0]
    iid, question_id, answer_id = uuid7(), uuid7(), uuid7()
    question = InterviewTurn(
        id=question_id, interview_id=iid, seq=1, role="interviewer", kind="opening",
        content="请介绍你做过的一项实践。",
    )
    answer = InterviewTurn(
        id=answer_id, interview_id=iid, seq=2, role="candidate", kind="answer",
        question_turn_id=question_id, content="我负责课程项目中的接口，并用测试核对结果。",
    )
    interview = Interview(
        id=iid, user_id=admin["id"], status="in_progress", started_at=utcnow(),
        type="general", duration_min=duration, outline=plan,
        assessment_plan=plan["assessment_plan"],
        input_snapshot={"title": "后端开发工程师", "jd_text": "使用 Python 开发接口并验证结果。"},
        model_routes_snapshot={task: copy.deepcopy(CONFIG)
                               for task in ("planner", "interviewer", "judge", "reporter")},
        usage={"calls": [], "total_tokens": used_tokens},
        engine_checkpoint={
            "phase": "topics", "session_version": 1, "event_seq": 0, "elapsed_ms": 30000,
            "turn_state": "judging", "used_tokens": used_tokens,
            "progress": new_progress(plan), "topic_index": -1,
            "topic_total": len(plan["topics"]), "topic_count_started": 0,
            "pending_action": "interviewer", "pending_answer_id": answer_id,
            "current_turn_id": question_id, "question_text": question.content,
            "pending_generation": {
                "action": "question", "kind": "question", "topic": first,
                "fallback": first["seed_question"],
            },
        },
    )
    db.add(interview)
    await db.flush()
    db.add_all([question, answer])
    await db.commit()
    return interview, answer


def observe_events(monkeypatch):
    events = []

    async def emit(iid, kind, data):
        events.append((kind, data))

    async def dispatch():
        return None

    monkeypatch.setattr(interviews, "emit", emit)
    monkeypatch.setattr(interviews, "dispatch_jobs", dispatch)
    return events


async def test_historical_usage_above_300000_does_not_block_next_question(db, admin, wire, monkeypatch):
    interview, answer = await pending_interview(db, admin)
    interview.usage = {
        "total_tokens": 301000,
        "calls": [{"task": "planner", "input_tokens": 10000, "output_tokens": 12000,
                   "estimated": True}],
    }
    await db.commit()
    events = observe_events(monkeypatch)
    requests = wire(lambda request: stream_completion("这个项目主要解决什么问题？"))

    await interviews.generate_pending(interview.id)
    await db.refresh(interview)
    await db.refresh(answer)

    assert len(requests) == 1 and json.loads(requests[0].content)["stream"] is True
    assert interview.status == "in_progress"
    assert interview.engine_checkpoint["turn_state"] == "awaiting_answer"
    assert interview.usage["total_tokens"] == 302220
    assert interview.usage["calls"][0]["estimated"] is True
    assert answer.content == "我负责课程项目中的接口，并用测试核对结果。"
    assert any(kind == "question.done" for kind, _ in events)
    assert not any(kind in ("provider.waiting", "session.completed") for kind, _ in events)


async def test_planner_can_repair_after_prior_attempts_cross_old_limit(db, admin, wire):
    interview, _ = await pending_interview(db, admin, used_tokens=0)
    interview.status = "preparing"
    interview.started_at = None
    await db.commit()
    attempts = []

    def provider(request):
        _, payload = request_data(request)
        attempts.append(payload)
        plan = copy.deepcopy(payload["schema_example"])
        if len(attempts) < 3:
            plan["topics"][0]["probe_points"][0]["fallback_question"] = "长" * 61
        return json_completion(plan, input_tokens=160000, output_tokens=100)

    wire(provider)
    await interviews.prepare_interview(interview.id)
    await db.refresh(interview)

    assert len(attempts) == 3
    assert interview.status == "ready", interview.error_message
    assert interview.usage["total_tokens"] == 480300
    assert len(interview.usage["planner_validation_errors"]) == 2


async def submit_synthetic_answer(db, interview):
    await db.refresh(interview)
    cp = copy.deepcopy(interview.engine_checkpoint)
    question = await db.get(InterviewTurn, cp["current_turn_id"])
    last_seq = await db.scalar(select(InterviewTurn.seq).where(
        InterviewTurn.interview_id == interview.id
    ).order_by(InterviewTurn.seq.desc()).limit(1))
    answer = InterviewTurn(
        id=uuid7(), interview_id=interview.id, seq=last_seq + 1,
        role="candidate", topic_id=question.topic_id, question_turn_id=question.id, kind="answer",
        content="没有问题" if cp["phase"] == "candidate_qa"
        else "我负责接口的实现和验证，先比较两种方案，再用对照测试确认结果与边界。",
    )
    db.add(answer)
    cp.update(pending_action="judge", pending_answer_id=answer.id, turn_state="judging")
    interview.engine_checkpoint = cp
    await db.commit()


@pytest.mark.parametrize("duration", [15, 30, 45])
async def test_complete_synthetic_interview_crosses_old_limit_through_real_gateway(
    db, admin, wire, monkeypatch, duration
):
    interview, _ = await pending_interview(db, admin, duration=duration, used_tokens=900000)
    events = observe_events(monkeypatch)

    def provider(request):
        body, payload = request_data(request)
        if body["stream"]:
            text = payload["fallback_question"]
            if payload.get("topic", {}).get("type") == "scenario" and not text.startswith("假设"):
                text = "假设" + text
            return stream_completion(text)
        assert body["messages"][0]["content"].startswith(SYSTEM["judge"])
        return json_completion({
            "intent": "answer", "answer_quality": "good", "suggested_action": "next",
            "assessments": [
                {"point_id": point["id"], "evidence_status": "sufficient",
                 "quote": payload["answer"], "reason": "明确说明了行动与验证。"}
                for point in payload["points"]
            ],
        }, input_tokens=1500, output_tokens=200)

    requests = wire(provider)
    await interviews.generate_pending(interview.id)
    for _ in range(40):
        await db.refresh(interview)
        if interview.status == "completed":
            break
        assert interview.engine_checkpoint["turn_state"] == "awaiting_answer"
        await submit_synthetic_answer(db, interview)
        await interviews.advance(interview.id)
    else:
        pytest.fail("The representative interview did not finish its planned coverage")

    assert interview.end_reason == "covered"
    assert completion_check(interview.outline, interview.engine_checkpoint["progress"])["complete"]
    assert interview.usage["total_tokens"] > 900000
    assert any(json.loads(request.content)["stream"] for request in requests)
    assert any(not json.loads(request.content)["stream"] for request in requests)
    assert not any(kind == "provider.waiting" for kind, _ in events)
    assert any(kind == "question.done" and data.get("kind") == "candidate_qa"
               for kind, data in events)
    assert sum(kind == "session.completed" for kind, _ in events) == 1
    report = await db.scalar(select(Report).where(Report.interview_id == interview.id))
    assert report is not None and report.status == "generating"


async def test_report_finishes_after_accumulated_usage_exceeds_60000(db, admin, wire):
    interview, _, _ = await saved_interview(db, admin)
    interview.model_routes_snapshot = {
        **interview.model_routes_snapshot, "reporter": copy.deepcopy(CONFIG)
    }
    await db.commit()

    def provider(request):
        _, payload = request_data(request)
        answer = payload["answers"][0]
        return json_completion({
            "assessments": [
                {"point_id": point["id"], "turn_id": answer["id"],
                 "revision": answer["revision"], "quote": answer["content"],
                 "reason": "回答有具体行动。", "score": 70, "evidence_status": "sufficient"}
                for point in payload["points"]
            ]
        }, input_tokens=65000, output_tokens=100)

    requests = wire(provider)
    await generate_report(interview.id)
    await db.refresh(interview)
    report = await db.scalar(select(Report).where(Report.interview_id == interview.id))
    await db.refresh(report)
    assert len(requests) == 2
    assert report.status == "ready", report.error
    assert interview.usage["report_tokens"] == 130200
