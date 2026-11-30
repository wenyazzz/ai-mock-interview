"""Control actions must preserve evidence, question identity and consumed budgets."""

import copy
import uuid

from test_interview_flow import client as flow_client
from test_interview_flow import create_ready
from test_technical_session_flow import checkpoint, submit

from app.core.database import async_session
from app.integrations.llm.gateway import Gateway
from app.model_registry import AnswerAttempt, Interview, InterviewTurn
from app.modules.interviews import service as interviews
from app.modules.interviews.domain.dialogue import checked_action

client = flow_client


def test_complex_control_is_confirmed_and_correction_keeps_original_attempt(client, monkeypatch):
    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)
    original_text = "我负责接口实现，项目使用 PostgreSQL，测试仍未完成。"
    original_request, original_receipt = client.portal.call(submit, iid, original_text)
    before = client.portal.call(checkpoint, iid)
    original_id = original_receipt["candidate_turn_id"]
    normal = Gateway.json

    async def propose(self, config, task, payload, **kwargs):
        if task == "judge" and "我刚才不是说" in payload.get("answer", ""):
            return {
                "intent": "answer",
                "assessments": [],
                "suggested_action": "next",
                "dialogue_action": {
                    "action": "transcription_correction",
                    "confidence": 0.96,
                    "contains_answer": False,
                    "target_turn_id": original_id,
                    "request_quote": payload["answer"],
                },
            }
        return await normal(self, config, task, payload, **kwargs)

    monkeypatch.setattr(Gateway, "json", propose)
    client.portal.call(submit, iid, "我刚才不是说已经完成了，识别漏掉了那个未字，请改一下。")
    pending = client.portal.call(checkpoint, iid)
    assert pending["turn_state"] == "confirming_control"
    assert pending["current_turn_id"] == before["current_turn_id"]
    assert pending["progress"] == before["progress"]
    action = pending["pending_control"]
    body = {
        "decision": "confirm",
        "target_turn_id": original_id,
        "content": "我负责接口实现，项目使用 PostgreSQL，测试未完成。",
    }
    response = client.post(f"/api/v1/interviews/{iid}/controls/{action['id']}/resolve", json=body)
    assert response.status_code == 200, response.text
    replay = client.post(f"/api/v1/interviews/{iid}/controls/{action['id']}/resolve", json=body)
    assert replay.json()["revision"] == response.json()["revision"] == 2

    async def inspect():
        async with async_session() as db:
            turn = await db.get(InterviewTurn, original_id)
            attempt = await db.get(AnswerAttempt, original_request["attempt_id"])
            current = await db.get(Interview, iid)
            return turn.content, attempt.content_hash, current.engine_checkpoint

    text, digest, after = client.portal.call(inspect)
    import hashlib

    assert text == original_text and digest == hashlib.sha256(text.encode()).hexdigest()
    assert after["current_turn_id"] == before["current_turn_id"]
    assert (
        after["progress"]["topics"][before["pending_topic_id"]]["follow_up_count"]
        == before["progress"]["topics"][before["pending_topic_id"]]["follow_up_count"]
    )


def test_semantic_clarify_preserves_question_and_mixed_answer_is_not_discarded(client, monkeypatch):
    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)
    original = Gateway.json

    async def propose(self, config, task, payload, **kwargs):
        if task == "semantic_control":
            return {
                "action": "clarify",
                "confidence": 0.98,
                "contains_answer": False,
                "request_quote": payload["answer"],
            }
        return await original(self, config, task, payload, **kwargs)

    monkeypatch.setattr(Gateway, "json", propose)
    before = client.portal.call(checkpoint, iid)
    client.portal.call(submit, iid, "这里说的相关经历是只包括实习，还是也可以讲课程实验？")
    after = client.portal.call(checkpoint, iid)
    assert after["current_turn_id"] == before["current_turn_id"]
    assert after["progress"] == before["progress"]
    assert after["clarification_text"]
    assert after["turn_state"] == "awaiting_answer"
    result = checked_action(
        {
            "action": "thinking",
            "confidence": 0.99,
            "contains_answer": True,
            "request_quote": "先让我想一下",
        },
        "先让我想一下，我倾向用异步队列，因为任务可以延迟完成。",
    )
    assert result.action == "answer"


def test_turn_completion_cache_and_late_semantic_result_cannot_close_new_attempt(
    client, monkeypatch
):
    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)
    cp = client.portal.call(checkpoint, iid)
    attempt = {
        "question_turn_id": cp["current_turn_id"],
        "attempt_id": str(uuid.uuid4()),
        "session_version": cp["session_version"],
        "mode": "voice",
    }
    receipt = client.portal.call(interviews.begin_answer, iid, attempt, str(uuid.uuid4()))
    payload = {
        "question_turn_id": attempt["question_turn_id"],
        "attempt_id": attempt["attempt_id"],
        "session_version": receipt["session_version"],
        "transcript": "缓存的关键问题是更新时保持一致性",
        "transcript_revision": 1,
    }
    calls = []

    async def judge(self, config, task, input, **kwargs):
        calls.append(task)
        return {"decision": "complete", "confidence": 0.95}

    monkeypatch.setattr(Gateway, "json", judge)
    first = client.post(f"/api/v1/interviews/{iid}/turn-completion", json=payload)
    second = client.post(
        f"/api/v1/interviews/{iid}/turn-completion", json={**payload, "transcript_revision": 2}
    )
    assert first.status_code == 200, first.text
    assert first.json()["decision"] == second.json()["decision"] == "complete"
    assert calls == ["turn_completion"]
    current = client.portal.call(checkpoint, iid)
    assert current["turn_state"] == "answering" and current["attempt_status"] == "active"

    async def slow_judge(self, config, task, input, **kwargs):
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            changed = copy.deepcopy(interview.engine_checkpoint)
            changed["turn_state"] = "thinking"
            interviews.bump(interview, changed)
            await db.commit()
        return {"decision": "complete", "confidence": 0.99}

    monkeypatch.setattr(Gateway, "json", slow_judge)
    client.portal.call(checkpoint, iid, {"turn_completion": {}})
    late = client.post(
        f"/api/v1/interviews/{iid}/turn-completion",
        json={**payload, "transcript": "我还想再解释一下另一个问题", "transcript_revision": 3},
    )
    assert late.json()["decision"] == "unknown"
