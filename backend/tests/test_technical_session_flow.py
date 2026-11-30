"""Focused integration paths for the interview contract, using isolated PostgreSQL and mock LLM."""

import copy
import uuid
from datetime import timedelta

import pytest
from test_interview_flow import client as flow_client
from test_interview_flow import create_ready

from app.core.database import async_session
from app.core.errors import AppError
from app.core.security import utcnow
from app.model_registry import Interview
from app.modules.interviews import service as interviews
from app.modules.interviews import service as live_controls
from app.modules.interviews.domain import session_clock

client = flow_client


async def checkpoint(iid, values=None):
    async with async_session() as db:
        interview = await db.get(Interview, iid)
        cp = copy.deepcopy(interview.engine_checkpoint)
        if values:
            cp.update(values)
            interview.engine_checkpoint = cp
            await db.commit()
        return cp


async def submit(iid, text, mode="text", source="typed", advance=True):
    cp = await checkpoint(iid)
    payload = {"question_turn_id": cp["current_turn_id"], "attempt_id": str(uuid.uuid4()), "session_version": cp["session_version"], "mode": mode}
    receipt = await interviews.begin_answer(iid, payload, str(uuid.uuid4()))
    payload.update(session_version=receipt["session_version"], text=text, source=source)
    accepted, _ = await interviews.submit_answer(iid, payload, str(uuid.uuid4()))
    if advance:
        await interviews.advance(iid)
    return payload, accepted


async def control(iid, action, **values):
    cp = await checkpoint(iid)
    await live_controls.handle_control(iid, {"action": action, "question_turn_id": cp["current_turn_id"], "session_version": cp["session_version"], **values}, str(uuid.uuid4()))
    return await checkpoint(iid)


def test_closing_budget_enters_qa_and_second_reply_precedes_completion(client, monkeypatch):
    iid = create_ready(client)
    events = []

    async def record(iid, event, data):
        events.append((event, data))

    monkeypatch.setattr(interviews, "emit", record)
    client.portal.call(interviews.start_session, iid)
    client.portal.call(checkpoint, iid, {"elapsed_ms": 780000, "clock_at": None})
    client.portal.call(submit, iid, "我做过课程项目，负责接口和对应测试。")
    cp = client.portal.call(checkpoint, iid)
    assert cp["phase"] == "candidate_qa"
    assert cp["completion_reason"] == "time_limit"
    client.portal.call(submit, iid, "这个岗位的日常职责是什么？")
    assert client.get(f"/api/v1/interviews/{iid}").json()["status"] == "in_progress"
    events.clear()
    client.portal.call(submit, iid, "这个岗位怎样做代码评审？")
    reply_index = next(i for i, (kind, data) in enumerate(events) if kind == "question.done" and data.get("finish_after_reply"))
    completed_index = next(i for i, (kind, _) in enumerate(events) if kind == "session.completed")
    assert reply_index < completed_index
    transcript = client.get(f"/api/v1/interviews/{iid}/transcript").json()["items"]
    assert "感谢你的交流" in transcript[-1]["content"]


def test_thinking_clarification_and_blocking_clock_preserve_question_budget(client, monkeypatch):
    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)
    before = client.portal.call(checkpoint, iid)
    thinking = client.portal.call(control, iid, "thinking")
    assert thinking["turn_state"] == "thinking"
    assert thinking["current_turn_id"] == before["current_turn_id"]
    assert thinking["progress"] == before["progress"]
    client.portal.call(control, iid, "continue")

    async def clarify():
        return await control(iid, "clarify", content="你指课程实践还是实习经历？")

    clarified = client.portal.call(clarify)
    assert clarified["turn_state"] == "awaiting_answer"
    assert clarified["current_turn_id"] == before["current_turn_id"]
    assert clarified["progress"] == before["progress"]
    assert clarified["clarification_text"]
    time = [utcnow()]
    monkeypatch.setattr(session_clock, "utcnow", lambda: time[0])
    monkeypatch.setattr(live_controls, "utcnow", lambda: time[0])
    client.portal.call(checkpoint, iid, {"elapsed_ms": 10000, "system_wait_ms": 0, "clock_at": time[0].isoformat()})

    async def media(action):
        await control(iid, action, playback_id="playback-test")

    client.portal.call(media, "playback_buffering")
    time[0] += timedelta(seconds=40)
    waiting = client.portal.call(interviews.snapshot, iid)
    assert waiting["elapsed_ms"] == 10000
    assert waiting["system_wait_ms"] == 40000
    client.portal.call(media, "playback_started")
    playing = client.portal.call(interviews.snapshot, iid)
    assert playing["elapsed_ms"] == 10000
    time[0] += timedelta(seconds=5)
    assert client.portal.call(interviews.snapshot, iid)["elapsed_ms"] == 15000


def test_capture_deadline_survives_reconnect_and_preserves_typed_recovery_once(client):
    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)
    cp = client.portal.call(checkpoint, iid)
    payload = {"question_turn_id": cp["current_turn_id"], "attempt_id": str(uuid.uuid4()), "session_version": cp["session_version"], "mode": "voice"}
    started = client.portal.call(interviews.begin_answer, iid, payload, str(uuid.uuid4()))
    payload["session_version"] = started["session_version"]
    client.portal.call(checkpoint, iid, {"elapsed_ms": 241000, "clock_at": None, "answer_started_elapsed_ms": 0})
    client.portal.call(interviews.check_session_boundary, iid)
    finalizing = client.portal.call(checkpoint, iid)
    assert finalizing["turn_state"] == "finalizing_answer"
    deadline = finalizing["finalization_deadline"]
    assert deadline
    restored = client.portal.call(interviews.snapshot, iid, True)
    assert restored["attempt_id"] == payload["attempt_id"]
    assert restored["attempt_status"] == "active"
    assert restored["finalization_deadline"] == deadline

    async def close_again():
        return await control(iid, "capture_closed", attempt_id=payload["attempt_id"])

    assert client.portal.call(close_again)["finalization_deadline"] == deadline
    client.portal.call(checkpoint, iid, {"finalization_deadline": (utcnow() - timedelta(seconds=1)).isoformat()})
    client.portal.call(interviews.check_session_boundary, iid)
    assert client.portal.call(checkpoint, iid)["turn_state"] == "recoverable_failure"
    payload.update(text="我负责课程项目接口，也验证过错误输入。", source="server_asr")
    with pytest.raises(AppError) as error:
        client.portal.call(interviews.submit_answer, iid, payload, str(uuid.uuid4()))
    assert error.value.code == "ASR_FINALIZATION_EXPIRED"
    payload["source"] = "typed"
    first, fresh = client.portal.call(interviews.submit_answer, iid, payload, str(uuid.uuid4()))
    again, duplicate = client.portal.call(interviews.submit_answer, iid, payload, str(uuid.uuid4()))
    assert fresh and not duplicate
    assert first["candidate_turn_id"] == again["candidate_turn_id"]
    transcript = client.get(f"/api/v1/interviews/{iid}/transcript").json()["items"]
    assert sum(turn["role"] == "candidate" for turn in transcript) == 1


def test_focused_practice_from_report_completes_without_full_interview_coverage(client):
    from app.modules.reports.service import generate_report

    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)
    client.portal.call(submit, iid, "我完成课程系统，负责接口与测试。")
    client.portal.call(submit, iid, "我负责接口实现，比较两种方案后用相同数据测试错误输入。")
    assert client.post(f"/api/v1/interviews/{iid}/end").status_code == 200
    client.portal.call(generate_report, iid)
    report = client.get(f"/api/v1/interviews/{iid}/report").json()
    assert report["status"] == "ready" and report["next_steps"]
    original = client.get(f"/api/v1/interviews/{iid}").json()
    created = client.post("/api/v1/interviews", json={"job_target_id": original["job_target_id"], "recruitment_stage": "campus", "type": "general", "duration_min": 5, "answer_mode": "text", "session_kind": "focused_practice", "source_report_id": report["id"], "practice_target_index": 0})
    assert created.status_code == 201, created.text
    practice_id = created.json()["id"]
    client.portal.call(interviews.prepare_interview, practice_id)
    assert client.get(f"/api/v1/interviews/{practice_id}").json()["status"] == "ready"
    client.portal.call(interviews.start_session, practice_id)
    client.portal.call(interviews.stop_interview_tasks)
    client.portal.call(interviews.generate_pending, practice_id)
    client.portal.call(submit, practice_id, "我先重现失败交错，用同一输入对照修改前后的记录，并检查是否出现重复结果。")
    finished = client.get(f"/api/v1/interviews/{practice_id}").json()
    assert finished["status"] == "completed"
    assert finished["end_reason"] == "practice_completed"
    client.portal.call(generate_report, practice_id)
    feedback = client.get(f"/api/v1/interviews/{practice_id}/report").json()
    assert feedback["status"] == "ready", feedback
    assert feedback["overall_score"] is None
    assert feedback["session_kind"] == "focused_practice"
    assert feedback["coverage"]["min_topic_count"] == 1


def test_task_submission_is_immutable_and_report_keeps_changed_code_provenance(client, monkeypatch):
    from app.modules.reports.service import generate_report

    setup_id = create_ready(client)
    original = client.get(f"/api/v1/interviews/{setup_id}").json()
    assert client.post(f"/api/v1/interviews/{setup_id}/cancel").status_code == 200
    created = client.post("/api/v1/interviews", json={"job_target_id": original["job_target_id"], "recruitment_stage": "campus", "type": "professional", "duration_min": 30, "answer_mode": "text"})
    assert created.status_code == 201, created.text
    iid = created.json()["id"]
    client.portal.call(interviews.prepare_interview, iid)
    client.portal.call(interviews.start_session, iid)

    async def show_task():
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            topic = next(topic for topic in interview.outline["topics"] if topic.get("task"))
            cp = copy.deepcopy(interview.engine_checkpoint)
            cp.update(phase="topics", pending_topic_id=topic["id"], topic_index=interview.outline["topics"].index(topic))
            cp["progress"]["topics"][topic["id"]]["started_elapsed_ms"] = interviews.effective_elapsed(interview, cp)
            await interviews.question(db, interview, cp, topic["seed_question"], "question", topic["id"])
            await db.commit()
            return topic

    topic = client.portal.call(show_task)
    visible = client.portal.call(interviews.snapshot, iid)["current_task"]
    assert visible["state"] == "presented"
    assert "reference_analysis" not in visible["material"]
    material_code = topic["task"]["code"]
    changed_line = "# candidate: inject a dependency timeout and inspect persisted state"
    code = material_code + changed_line + "\n"
    changed_line_number = len(material_code.splitlines()) + 1
    body = {"client_submission_id": str(uuid.uuid4()), "material_revision": topic["task"]["version"], "code": code, "explanation": "我会先注入依赖超时，确认已提交状态，再比较重试前后的结果。", "verification_plan": "对照依赖成功、超时和恢复后的结果；尚未执行。"}
    # Advance explicitly so the persisted discussion state can be inspected before generation.
    monkeypatch.setattr(interviews, "schedule_advance", lambda iid: None)
    endpoint = f"/api/v1/interviews/{iid}/tasks/{topic['id']}/submissions"
    submitted = client.post(endpoint, json=body)
    assert submitted.status_code == 200, submitted.text
    receipt = submitted.json()
    assert receipt["execution_status"] == "not_executed"
    assert client.post(endpoint, json=body).json() == receipt
    conflict = client.post(endpoint, json={**body, "explanation": "同一个标识不能覆盖原提交"})
    assert conflict.status_code == 409
    discussion = client.portal.call(interviews.snapshot, iid)["current_task"]
    assert discussion["state"] == "discussion"
    assert discussion["submission"]["id"] == receipt["id"]
    transcript = client.get(f"/api/v1/interviews/{iid}/transcript").json()["items"]
    candidate = next(turn for turn in transcript if turn["id"] == receipt["candidate_turn_id"])
    assert changed_line in candidate["content"]
    assert material_code.splitlines()[0] not in candidate["content"]
    assert "未执行" in candidate["content"]
    client.portal.call(interviews.advance, iid)
    after = client.portal.call(checkpoint, iid)
    assert after["question_kind"] == "follow_up"
    assert after["pending_topic_id"] == topic["id"]
    assert after["task_states"][topic["id"]]["submission"]["id"] == receipt["id"]
    assert client.post(f"/api/v1/interviews/{iid}/end").status_code == 200
    client.portal.call(generate_report, iid)
    report = client.get(f"/api/v1/interviews/{iid}/report").json()
    assert report["status"] == "ready", report
    review = next(review for review in report["question_reviews"] if review["topic_id"] == topic["id"])
    artifact = review["artifacts"][0]
    assert artifact["artifact_id"] == receipt["id"]
    assert artifact["candidate_turn_id"] == receipt["candidate_turn_id"]
    assert artifact["revision"] == 1 and artifact["material_revision"] == body["material_revision"]
    assert artifact["execution_status"] == "not_executed"
    assert artifact["code"] == code
    assert artifact["candidate_changed_lines"] == [changed_line_number]
