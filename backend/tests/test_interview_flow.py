"""Real PostgreSQL API flow, evidence scope and persistence idempotence."""

import uuid

import pytest
from conftest import flow_client

client = flow_client


def create_ready(client):
    from app.modules.interviews.service import prepare_interview

    response = client.post(
        "/api/v1/setup",
        json={
            "username": "interview_test_" + uuid.uuid4().hex[:8],
            "password": "test-flow-password",
            "nickname": "测试",
        },
    )
    if response.status_code == 409:
        client.post(
            "/api/v1/auth/login", json={"username": "flowtester", "password": "test-flow-password"}
        )
    cid = client.post(
        "/api/v1/model-configs",
        json={
            "name": "测试模型",
            "preset": "mock",
            "base_url": "http://localhost:9999/v1",
            "model": "mock-model",
            "api_key": "",
        },
    ).json()["id"]
    result = client.post("/api/v1/model-configs/test", json={"id": cid})
    assert result.status_code == 200, result.text
    assert result.json()["ok"]
    assigned = client.put("/api/v1/model-assignments", json={"assignments": {"default": cid}})
    assert assigned.status_code == 200, assigned.text
    position = client.get("/api/v1/positions").json()["items"][1]
    job = client.post("/api/v1/job-targets", json={"position_id": position["id"]})
    assert job.status_code == 201, job.text
    body = {
        "job_target_id": job.json()["id"],
        "recruitment_stage": "campus",
        "type": "general",
        "duration_min": 15,
        "answer_mode": "text",
    }
    created = client.post(
        "/api/v1/interviews",
        json=body,
        headers={"Idempotency-Key": "interview-flow-" + uuid.uuid4().hex},
    )
    assert created.status_code == 201, created.text
    iid = created.json()["id"]
    client.portal.call(prepare_interview, iid)
    assert client.get("/api/v1/interviews/" + iid).json()["status"] == "ready"
    return iid


def event_of(socket, kind):
    for _ in range(100):
        event = socket.receive_json()
        if event["type"] == "error":
            raise AssertionError(event)
        if event["type"] == kind:
            return event["data"]
    raise AssertionError("no " + kind)


def send(socket, kind, data=None):
    socket.send_json({"type": kind, "client_msg_id": str(uuid.uuid4()), "data": data or {}})


def answer(socket, question, text):
    attempt = str(uuid.uuid4())
    payload = {
        "question_turn_id": question["turn_id"],
        "attempt_id": attempt,
        "session_version": question["session_version"],
        "mode": "text",
    }
    send(socket, "answer.start", payload)
    started = event_of(socket, "answer.started")
    payload.update(session_version=started["session_version"], text=text, source="typed")
    send(socket, "answer.text", payload)
    receipt = event_of(socket, "answer.accepted")
    return payload, receipt


def test_text_interview_to_full_report_with_real_persistence(client):
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        snapshot = event_of(socket, "session.snapshot")
        assert snapshot["status"] == "ready"
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        for _ in range(15):
            answer(
                socket,
                q,
                "我负责实现和验证，比较两种方案后选择较容易测试的一种，并通过对照测试确认结果。",
            )
            q = event_of(socket, "question.done")
            if q["kind"] == "candidate_qa":
                answer(socket, q, "没有问题")
                event_of(socket, "session.completed")
                break
        else:
            raise AssertionError("interview did not complete")
    from sqlalchemy import select

    from app.core.database import async_session
    from app.integrations.llm.prompt_versions import PROMPT_VERSIONS
    from app.model_registry import Interview, Report, ReportSnapshot
    from app.modules.reports.service import generate_report

    client.portal.call(generate_report, iid)
    report = client.get(f"/api/v1/interviews/{iid}/report")
    assert report.status_code == 200, report.text
    data = report.json()
    assert data["report_scope"] == "full", data
    assert data["overall_score"] is not None
    async def check_report_versions():
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            stored_report = await db.get(Report, data["id"])
            saved = await db.scalar(select(ReportSnapshot).where(
                ReportSnapshot.report_id == data["id"], ReportSnapshot.revision == data["revision"]
            ))
            assert interview.prompt_versions["reporter"] == PROMPT_VERSIONS["reporter"]
            model = interview.model_routes_snapshot["reporter"]
            expected = f"{model['id']}:v{model['version']}/reporter:{PROMPT_VERSIONS['reporter']}"
            assert data["evaluator_version"] == stored_report.evaluator_version == expected
            assert saved is not None
            assert saved.config_snapshot["prompt_versions"] == interview.prompt_versions
            assert saved.payload["evaluator_version"] == expected

    client.portal.call(check_report_versions)
    assert data["coverage"]["assessable_topic_count"] >= 3
    assert all(d["score"] is not None for d in data["dimensions"])
    transcript = client.get(f"/api/v1/interviews/{iid}/transcript").json()["items"]
    candidate_by_id = {t["id"]: t["content"] for t in transcript if t["role"] == "candidate"}
    for dimension in data["dimensions"]:
        for evidence in dimension["evidence"]:
            assert evidence["quote"] in candidate_by_id[evidence["turn_id"]]
    again = client.get(f"/api/v1/interviews/{iid}/report").json()
    assert again["id"] == data["id"] and again["revision"] == data["revision"]


def test_duplicate_answer_receipt_and_conflicting_content(client):
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        payload, receipt = answer(socket, q, "我在课程中负责实现接口并写了测试验证结果。")
        next_q = event_of(socket, "question.done")
        send(socket, "answer.text", payload)
        same = event_of(socket, "answer.accepted")
        assert same["candidate_turn_id"] == receipt["candidate_turn_id"]
        send(socket, "answer.text", {**payload, "text": "不同的回答内容"})
        event = socket.receive_json()
        assert event["type"] == "error" and event["data"]["code"] == "CONTENT_CONFLICT"
        send(socket, "session.resume")
        snapshot = event_of(socket, "session.snapshot")
        assert snapshot["current_turn_id"] == next_q["turn_id"]
        transcript = snapshot["transcript"]
        assert sum(t["role"] == "candidate" for t in transcript) == 1


@pytest.mark.parametrize("legacy", [False, True], ids=["technical-v3", "legacy"])
def test_reconnect_preserves_committed_answer_and_uses_versioned_attempt_recovery(client, legacy):
    from sqlalchemy import select

    from app.core.database import async_session
    from app.model_registry import AnswerAttempt, Interview

    iid = create_ready(client)
    if legacy:
        async def use_legacy_recovery():
            async with async_session() as db:
                interview = await db.get(Interview, iid)
                interview.input_snapshot = {
                    key: value for key, value in interview.input_snapshot.items()
                    if key != "strategy_version"
                }
                await db.commit()

        client.portal.call(use_legacy_recovery)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        payload = {
            "question_turn_id": q["turn_id"],
            "attempt_id": str(uuid.uuid4()),
            "session_version": q["session_version"],
            "mode": "text",
        }
        send(socket, "answer.start", payload)
        started = event_of(socket, "answer.started")
        payload["session_version"] = started["session_version"]
    new_ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={new_ticket}") as socket:
        snapshot = event_of(socket, "session.snapshot")
        assert snapshot["attempt_id"] == payload["attempt_id"]
        assert snapshot["current_turn_id"] == payload["question_turn_id"]
        if legacy:
            assert snapshot["attempt_status"] == "invalidated"
            assert snapshot["turn_state"] == "awaiting_answer"
            send(socket, "answer.text", {**payload, "text": "旧回答不能进入新作答", "source": "typed"})
            event = socket.receive_json()
            assert event["type"] == "error" and event["data"]["code"] == "STALE_ATTEMPT"
            q = {"turn_id": snapshot["current_turn_id"], "session_version": snapshot["session_version"]}
            new_payload, receipt = answer(socket, q, "我负责课程项目接口并使用测试验证功能。")
        else:
            assert snapshot["attempt_status"] == "active"
            assert snapshot["turn_state"] == "answering"
            assert snapshot["session_version"] == payload["session_version"]
            send(socket, "answer.start", payload)
            resumed = event_of(socket, "answer.started")
            assert resumed["attempt_id"] == payload["attempt_id"]
            assert resumed["session_version"] == snapshot["session_version"]
            new_payload = {**payload, "text": "我负责课程项目接口并使用测试验证功能。", "source": "typed"}
            send(socket, "answer.text", new_payload)
            receipt = event_of(socket, "answer.accepted")
            assert receipt["attempt_id"] == payload["attempt_id"]
        q = event_of(socket, "question.done")
    new_ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={new_ticket}") as socket:
        snapshot = event_of(socket, "session.snapshot")
        candidates = [t for t in snapshot["transcript"] if t["role"] == "candidate"]
        assert len(candidates) == 1 and candidates[0]["id"] == receipt["candidate_turn_id"]
        send(socket, "answer.text", new_payload)
        again = event_of(socket, "answer.accepted")
        assert again["candidate_turn_id"] == receipt["candidate_turn_id"]
        assert again["attempt_id"] == receipt["attempt_id"]

    async def check_saved_attempts():
        async with async_session() as db:
            attempts = (await db.scalars(select(AnswerAttempt).where(AnswerAttempt.interview_id == iid))).all()
            assert len(attempts) == (2 if legacy else 1)
            committed = [attempt for attempt in attempts if attempt.status == "committed"]
            assert len(committed) == 1
            assert committed[0].candidate_turn_id == receipt["candidate_turn_id"]
            if legacy:
                assert (await db.get(AnswerAttempt, payload["attempt_id"])).status == "invalidated"

    client.portal.call(check_saved_attempts)


def test_only_intro_produces_brief_not_scores(client):
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我是应届生，学习过后端开发并完成过课程项目。")
        event_of(socket, "question.done")
        send(socket, "session.end")
        event_of(socket, "session.completed")
    from app.modules.reports.service import generate_report

    client.portal.call(generate_report, iid)
    data = client.get(f"/api/v1/interviews/{iid}/report").json()
    assert data["report_scope"] == "brief"
    assert data["overall_score"] is None and data["grade"] is None
    assert all(d["score"] is None for d in data["dimensions"])
    assert client.get(f"/api/v1/interviews/{iid}/transcript").json()["items"]


def test_cancelled_outline_cannot_reactivate_interview(client, monkeypatch):
    iid = create_ready(client)
    response = client.post(f"/api/v1/interviews/{iid}/cancel")
    assert response.status_code == 200
    from app.modules.interviews.service import prepare_interview

    client.portal.call(prepare_interview, iid)
    assert client.get(f"/api/v1/interviews/{iid}").json()["status"] == "cancelled"


def test_report_references_must_match_the_specific_candidate_turn():
    from app.model_registry import InterviewTurn
    from app.modules.reports.service import validate_evaluation

    topic = {"assessment_point_ids": ["knowledge_core"]}
    answers = [
        InterviewTurn(
            id="a1", role="candidate", kind="answer", content="我的观点是异步复制不能保证零丢失。"
        )
    ]
    result = {
        "assessments": [
            {
                "point_id": "knowledge_core",
                "turn_id": "a_other",
                "quote": "我的观点",
                "reason": "r",
                "evidence_status": "sufficient",
                "score": 90,
            },
            {
                "point_id": "knowledge_core",
                "turn_id": "a1",
                "quote": "绝对不会丢失",
                "reason": "r",
                "evidence_status": "sufficient",
                "score": 90,
            },
            {
                "point_id": "knowledge_core",
                "turn_id": "a1",
                "quote": "异步复制不能保证零丢失",
                "reason": "明确解释了边界",
                "evidence_status": "sufficient",
                "score": 75,
            },
        ]
    }
    valid, clean = validate_evaluation(result, topic, answers)
    assert not clean and len(valid) == 1
    assert valid[0]["score"] == 75


def test_model_failure_retries_only_pending_question_without_rejudging(client, monkeypatch):
    from app.core.errors import AppError
    from app.integrations.llm.gateway import Gateway
    from app.modules.interviews.service import snapshot

    original = Gateway.stream
    failures = {"count": 0}

    async def fail_once(self, config, task, payload):
        if task == "interviewer" and failures["count"] == 0:
            failures["count"] += 1
            raise AppError(502, "MODEL_API_ERROR", "模型暂不可用")
        async for chunk in original(self, config, task, payload):
            yield chunk

    monkeypatch.setattr(Gateway, "stream", fail_once)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        _, receipt = answer(socket, q, "我负责课程项目接口并通过测试验证功能。")
        event_of(socket, "provider.waiting")
        saved = client.portal.call(snapshot, iid)
        assert saved["candidate_turn_id"] == receipt["candidate_turn_id"]
        assert saved["turn_state"] == "waiting_model"
        assert saved["retry_deadline"]
        response = client.post(
            f"/api/v1/interviews/{iid}/resume",
            json={"request_id": str(uuid.uuid4()), "session_version": saved["session_version"]},
        )
        assert response.status_code == 200, response.text
        q = event_of(socket, "question.done")
        state = client.portal.call(snapshot, iid)
        assert state["retry_deadline"] is None
        assert sum(t["role"] == "candidate" for t in state["transcript"]) == 1
        assert q["kind"] == "question"


def test_partial_stream_is_interrupted_and_recovery_replaces_old_turn(client, monkeypatch):
    from app.core.errors import AppError
    from app.integrations.llm.gateway import Gateway
    from app.modules.interviews.service import snapshot

    original = Gateway.stream
    failed = {"done": False}

    async def interrupt_once(self, config, task, payload):
        if not failed["done"]:
            failed["done"] = True
            yield "先谈谈你负责的工作。"
            raise AppError(502, "MODEL_API_ERROR", "连接中断")
        async for part in original(self, config, task, payload):
            yield part

    monkeypatch.setattr(Gateway, "stream", interrupt_once)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我在课程项目中实现了接口并编写测试。")
        delta = event_of(socket, "question.delta")
        waiting = event_of(socket, "provider.waiting")
        saved = client.portal.call(snapshot, iid)
        assert saved["question_text"] == delta["text"]
        assert saved["turn_state"] == "waiting_model"
        interrupted = next(t for t in saved["transcript"] if t["id"] == delta["turn_id"])
        assert interrupted["interrupted"]
        response = client.post(
            f"/api/v1/interviews/{iid}/resume",
            json={"request_id": str(uuid.uuid4()), "session_version": waiting["session_version"]},
        )
        assert response.status_code == 200
        replacement = event_of(socket, "question.done")
        assert replacement["turn_id"] != delta["turn_id"]
        saved = client.portal.call(snapshot, iid)
        actual = next(t for t in saved["transcript"] if t["id"] == replacement["turn_id"])
        assert actual["supersedes_turn_id"] == delta["turn_id"]
        assert sum(t["role"] == "candidate" for t in saved["transcript"]) == 1


def test_user_end_during_stream_drops_late_output(client, monkeypatch):
    import asyncio

    from app.integrations.llm.gateway import Gateway

    gate = None

    async def blocked(self, config, task, payload):
        nonlocal gate
        gate = asyncio.Event()
        yield "请先说明课程项目目标。"
        await gate.wait()
        yield "你负责了什么？"

    monkeypatch.setattr(Gateway, "stream", blocked)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我负责实现课程项目接口并通过测试验证。")
        delta = event_of(socket, "question.delta")
        response = client.post(f"/api/v1/interviews/{iid}/end", json={})
        assert response.status_code == 200
        event_of(socket, "session.completed")
        assert gate is not None
        client.portal.call(gate.set)
        client.portal.call(asyncio.sleep, 0.03)
    transcript = client.get(f"/api/v1/interviews/{iid}/transcript").json()["items"]
    output = next(t for t in transcript if t["id"] == delta["turn_id"])
    assert "你负责了什么" not in output["content"]
    assert client.get(f"/api/v1/interviews/{iid}").json()["status"] == "completed"


def test_model_end_suggestion_cannot_end_the_interview(client, monkeypatch):
    from app.integrations.llm.gateway import Gateway

    original = Gateway.json

    async def fake_end(self, config, task, payload, **options):
        if task == "judge":
            return {
                "intent": "end",
                "answer_quality": "partial",
                "assessments": [],
                "missing_point_ids": [],
                "suggested_action": "next",
                "follow_up_focus": "",
            }
        return await original(self, config, task, payload, **options)

    monkeypatch.setattr(Gateway, "json", fake_end)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我负责课程项目接口并使用测试验证功能。")
        q = event_of(socket, "question.done")
        answer(socket, q, "我比较了不同方案并通过实验测试各自的边界。")
        q = event_of(socket, "question.done")
        assert q["kind"] == "follow_up"
        assert client.get(f"/api/v1/interviews/{iid}").json()["status"] == "in_progress"


def test_project_question_keeps_introduction_and_previous_topic_answers(client, monkeypatch):
    from app.integrations.llm.gateway import Gateway

    original_stream, original_json = Gateway.stream, Gateway.json
    questions, judgements = [], []

    async def observe_stream(self, config, task, payload):
        questions.append(payload)
        async for part in original_stream(self, config, task, payload):
            yield part

    async def observe_json(self, config, task, payload, **options):
        if task == "judge":
            judgements.append(payload)
        return await original_json(self, config, task, payload, **options)

    monkeypatch.setattr(Gateway, "stream", observe_stream)
    monkeypatch.setattr(Gateway, "json", observe_json)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    introduction = "我做了校园知识问答助手，主要负责 Python 检索接口。"
    project_answer = "助手给同学查课程资料，我负责检索接口、文档切分和测试。"
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        opening = event_of(socket, "question.done")
        assert "介绍" in opening["text"]
        answer(socket, opening, introduction)
        project = event_of(socket, "question.done")
        assert questions[0]["question_stage"] == "project_intro"
        assert questions[0]["introduction"] == introduction
        assert questions[0]["current_question"] == opening["text"]
        assert questions[0]["topic"]["type"] == "project_deep_dive"
        answer(socket, project, project_answer)
        followup = event_of(socket, "question.done")
        assert followup["kind"] == "follow_up"
        payload = questions[-1]
        assert payload["introduction"] == introduction
        assert payload["current_question"] == project["text"]
        assert [t["content"] for t in payload["topic_history"]] == [
            project["text"],
            project_answer,
        ]
        assert project["text"] in payload["asked_questions"]
        assert judgements[-1]["topic_history"] == payload["topic_history"]
        assert {p["id"] for p in judgements[-1]["points"]} == set(
            payload["topic"]["assessment_point_ids"]
        )
        assert payload["question_basis"]["candidate_refs"][0]["quote"] == project_answer
        assert judgements[-1]["question_basis"] == questions[0]["question_basis"]
        candidate_sources = payload["candidate_sources"]
        assert all(source["kind"] == "answer" for source in candidate_sources)
        assert {source["text"] for source in candidate_sources} == {introduction, project_answer}

        async def stored_basis():
            from app.core.database import async_session
            from app.model_registry import Interview

            async with async_session() as db:
                value = await db.get(Interview, iid)
                return value.engine_checkpoint["question_bases"][followup["turn_id"]]

        assert client.portal.call(stored_basis) == payload["question_basis"]


@pytest.mark.parametrize("invalid", ["missing_version", "job_as_candidate", "fake_quote"])
def test_new_outline_cannot_bypass_source_validation(client, monkeypatch, invalid):
    from app.core.database import async_session
    from app.integrations.llm.gateway import Gateway
    from app.model_registry import Interview
    from app.modules.interviews.service import prepare_interview

    iid = create_ready(client)

    async def reset_preparation():
        async with async_session() as db:
            value = await db.get(Interview, iid)
            value.status = "preparing"
            value.resource_version += 1
            await db.commit()

    original = Gateway.json

    async def invalid_outline(self, config, task, payload, **options):
        plan = await original(self, config, task, payload, **options)
        if task == "planner":
            if invalid == "missing_version":
                plan.pop("grounding_version")
            else:
                ref = dict(plan["topics"][0]["job_refs"][0])
                if invalid == "fake_quote":
                    ref["quote"] = "已上线百万用户平台"
                    plan["topics"][0]["job_refs"] = [ref]
                else:
                    plan["topics"][0]["candidate_refs"] = [ref]
        return plan

    monkeypatch.setattr(Gateway, "json", invalid_outline)
    client.portal.call(reset_preparation)
    client.portal.call(prepare_interview, iid)
    assert client.get(f"/api/v1/interviews/{iid}").json()["status"] == "failed"


def test_truncated_planner_does_not_repeat_the_same_output_budget(client, monkeypatch):
    from app.core.database import async_session
    from app.core.errors import AppError
    from app.integrations.llm.gateway import Gateway
    from app.model_registry import Interview
    from app.modules.interviews.service import prepare_interview

    iid = create_ready(client)

    async def reset_preparation():
        async with async_session() as db:
            value = await db.get(Interview, iid)
            value.status = "preparing"
            value.resource_version += 1
            await db.commit()

    attempts = []

    async def truncated(self, config, task, payload, **options):
        attempts.append(task)
        raise AppError(502, "MODEL_OUTPUT_LIMIT", "请提高 PLANNER_MAX_TOKENS")

    monkeypatch.setattr(Gateway, "json", truncated)
    client.portal.call(reset_preparation)
    client.portal.call(prepare_interview, iid)
    result = client.get(f"/api/v1/interviews/{iid}").json()
    assert result["status"] == "failed"
    assert "PLANNER_MAX_TOKENS" in result["error_message"]
    assert attempts == ["planner"]


def test_unsupported_project_scale_is_rejected_before_streaming_to_candidate(client, monkeypatch):
    from app.integrations.llm.gateway import Gateway

    attempts = []

    async def invented_scale(self, config, task, payload):
        attempts.append(payload)
        yield "你这个项目已经支持 100 万用户，如果响应变慢会怎样排查？"

    monkeypatch.setattr(Gateway, "stream", invented_scale)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        opening = event_of(socket, "question.done")
        answer(socket, opening, "我做了课程知识问答助手。")
        emitted = []
        for _ in range(100):
            event = socket.receive_json()
            assert event["type"] != "error", event
            if event["type"] == "question.delta":
                emitted.append(event["data"]["text"])
            if event["type"] == "question.done":
                assert "100" not in event["data"]["text"]
                break
        else:
            raise AssertionError("project question did not finish")
        assert "100" not in "".join(emitted)
        assert attempts and attempts[0]["question_basis"]["candidate_refs"]


def test_selected_resume_project_stays_bound_when_later_answer_omits_its_name(client, monkeypatch):
    from app.core.database import async_session
    from app.integrations.llm.gateway import Gateway
    from app.model_registry import Interview
    from app.modules.interviews.domain.grounding import build_source_catalog

    iid = create_ready(client)

    async def add_two_project_snapshot():
        async with async_session() as db:
            value = await db.get(Interview, iid)
            snapshot = dict(value.input_snapshot)
            snapshot["resume"] = {"projects": [
                {"name": "代码助手", "description": "实现模型适配。"},
                {"name": "课程平台", "description": "实现课程资料检索。"},
            ]}
            snapshot["source_catalog"] = build_source_catalog(snapshot)
            value.input_snapshot = snapshot
            outline = dict(value.outline)
            outline["topics"][0]["candidate_refs"] = [{
                "source_id": "resume:projects:0:name", "quote": "代码助手",
            }]
            value.outline = outline
            await db.commit()

    client.portal.call(add_two_project_snapshot)
    payloads = []
    original = Gateway.stream

    async def observe(self, config, task, payload):
        payloads.append(payload)
        async for delta in original(self, config, task, payload):
            yield delta

    monkeypatch.setattr(Gateway, "stream", observe)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        opening = event_of(socket, "question.done")
        answer(socket, opening, "我主要介绍课程平台，我负责资料检索接口。")
        project = event_of(socket, "question.done")
        answer(socket, project, "主要帮助同学检索课程资料。")
        event_of(socket, "question.done")
        for payload in payloads:
            refs = payload["question_basis"]["candidate_refs"]
            assert any(ref["source_id"] == "resume:projects:1:name" for ref in refs)
            assert not any(ref["source_id"].startswith("resume:projects:0:") for ref in refs)


def test_internal_probe_goals_never_become_interviewer_questions(client, monkeypatch):
    from app.integrations.llm.gateway import Gateway

    async def internal_instructions(self, config, task, payload):
        yield "追问个人贡献边界、替代方案与取舍依据"

    monkeypatch.setattr(Gateway, "stream", internal_instructions)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我完成过课程问答项目。")
        project = event_of(socket, "question.done")
        assert "追问个人贡献" not in project["text"]
        answer(socket, project, "我负责实现课程检索接口，并通过测试确认功能。")
        followup = event_of(socket, "question.done")
        assert followup["kind"] == "follow_up"
        assert not followup["text"].startswith(("追问", "确认", "考察"))
        assert "？" in followup["text"] or followup["text"].startswith("请")
        assert followup["text"] != project["text"]


def test_complete_question_is_preserved_when_model_appends_more_questions(client, monkeypatch):
    from app.integrations.llm.gateway import Gateway

    calls = []
    first_question = "你在这个项目里主要负责哪个模块？"

    async def extra_questions(self, config, task, payload):
        calls.append(payload)
        yield first_question
        yield "为什么选这个方案？追问准备：接着验证结果。"

    monkeypatch.setattr(Gateway, "stream", extra_questions)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        opening = event_of(socket, "question.done")
        answer(socket, opening, "我做过一个知识问答助手。")
        project = event_of(socket, "question.done")
        assert project["text"] == first_question
        assert len(calls) == 1
    transcript = client.get(f"/api/v1/interviews/{iid}/transcript").json()["items"]
    attempts = [t for t in transcript if t["kind"] == "question"]
    assert len(attempts) == 1 and not attempts[0]["interrupted"]


def test_question_retains_technical_names_and_consumes_provider_usage(client, monkeypatch):
    import asyncio
    import json

    import httpx

    from app.core.database import async_session
    from app.model_registry import Interview, InterviewTurn
    from app.modules.interviews import service as interviews

    question = "请解释 Node.js 的事件循环。"
    release_tail, settled = asyncio.Event(), asyncio.Event()
    requests = []
    actual_client = httpx.AsyncClient
    original_settle = interviews.settle_generation_usage

    def event(value):
        return ("data: " + json.dumps(value, ensure_ascii=False) + "\n\n").encode()

    class ProviderStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield event({"choices": [{"delta": {"content": "请解释 Node."}}]})
            yield event({"choices": [{"delta": {"content": "js 的事件循环。"}}]})
            await release_tail.wait()
            yield event({"choices": [{"delta": {"content": "请再解释 HTTP/1.1 的长连接机制。"}}]})
            yield event({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 12}})
            yield b"data: [DONE]\n\n"

    def provider(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, stream=ProviderStream(), headers={"content-type": "text/event-stream"})

    async def record_settlement(*args):
        await original_settle(*args)
        settled.set()

    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    monkeypatch.setattr(interviews, "settle_generation_usage", record_settlement)
    iid = create_ready(client)

    async def use_http_provider():
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            routes = {**interview.model_routes_snapshot}
            routes["interviewer"] = {
                **routes["interviewer"], "preset": "custom", "base_url": "https://provider.invalid/v1",
            }
            interview.model_routes_snapshot = routes
            await db.commit()

    client.portal.call(use_http_provider)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我做过一个课程检索项目。")
        project = event_of(socket, "question.done")
        assert project["text"] == question
        assert not settled.is_set()

        async def finish_tail():
            release_tail.set()
            await asyncio.wait_for(settled.wait(), timeout=2)
            async with async_session() as db:
                interview = await db.get(Interview, iid)
                calls = interview.usage["calls"]
                generated = [call for call in calls if call["task"] == "interviewer"]
                assert len(generated) == 1
                assert generated[0]["input_tokens"] == 100
                assert generated[0]["output_tokens"] == 12
                assert generated[0]["estimated"] is False
                total = sum(call["input_tokens"] + call["output_tokens"] for call in calls)
                assert interview.usage["total_tokens"] == interview.engine_checkpoint["used_tokens"] == total
                stored = await db.get(InterviewTurn, project["turn_id"])
                assert stored.content == question
                assert interview.engine_checkpoint["question_text"] == question

        client.portal.call(finish_tail)
    assert len(requests) == 1
    assert requests[0]["stream_options"] == {"include_usage": True}


def test_question_with_quoted_uncertainty_has_only_one_request():
    from app.modules.interviews.service import checked_question

    question = "你刚才说不知道怎么做评测，如果重新做一次，你会从哪一步开始？"
    assert checked_question(question, "") == question
    assert checked_question("你怎么判断并发更新是否会丢数据？", "") == "你怎么判断并发更新是否会丢数据？"
    assert checked_question("follow_up_focus: 确认职责。你具体负责哪个模块？", "") == ""
    assert checked_question("你负责哪些部分，为什么选这个方案，如何验证结果？", "") == ""


def test_project_request_does_not_bundle_independent_goals():
    from app.modules.interviews.service import checked_question

    assert checked_question("请介绍项目背景、个人职责、方案选型和实验结果。", "") == ""
    assert checked_question("你怎样在 Redis、MySQL 之间选择？", "") == "你怎样在 Redis、MySQL 之间选择？"


def test_scenario_question_uses_a_hypothesis_when_model_returns_project_review(client, monkeypatch):
    from app.integrations.llm.gateway import Gateway

    original = Gateway.stream
    observed = []

    async def project_review(self, config, task, payload):
        observed.append(payload)
        if payload["topic"]["type"] == "scenario" and payload["action"] == "question":
            yield "你刚才提到的项目，主要解决什么问题？"
        else:
            async for delta in original(self, config, task, payload):
                yield delta

    monkeypatch.setattr(Gateway, "stream", project_review)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        for _ in range(15):
            answer(socket, q, "我独立实现检索接口，用同一组问题对比两版结果，并保留失败样例。")
            q = event_of(socket, "question.done")
            if observed[-1]["topic"]["type"] == "scenario":
                assert q["kind"] == "question"
                assert q["text"].startswith(("假设", "如果"))
                assert "主要解决什么问题" not in q["text"]
                break
        else:
            raise AssertionError("interview did not enter a scenario")


@pytest.mark.parametrize("repeated", ["这段经历中，哪部分是你独立完成的？", "请介绍你负责的工作"])
def test_repeated_model_question_cannot_reappear_as_final_fallback(client, monkeypatch, repeated):
    from app.integrations.llm.gateway import Gateway

    async def same_question(self, config, task, payload):
        yield repeated

    monkeypatch.setattr(Gateway, "stream", same_question)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我做过一个课程检索项目。")
        project = event_of(socket, "question.done")
        assert project["text"] == repeated
        answer(socket, project, "检索接口这部分是我独立实现的。")
        followup = event_of(socket, "question.done")
        assert followup["text"] != repeated


def test_judge_failures_switch_topics_without_repeated_probe_or_false_evidence(client, monkeypatch):
    from app.core.database import async_session
    from app.core.errors import AppError
    from app.integrations.llm.gateway import Gateway
    from app.model_registry import Interview, InterviewTurn

    original = Gateway.json

    async def failed_judge(self, config, task, payload, **options):
        if task == "judge":
            raise AppError(
                504,
                "MODEL_TIMEOUT",
                "超时",
                {"provider_status": 504, "candidate_text": "不能放进诊断"},
            )
        return await original(self, config, task, payload, **options)

    monkeypatch.setattr(Gateway, "json", failed_judge)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我做过一个课程检索项目。")
        project = event_of(socket, "question.done")
        _, receipt = answer(socket, project, "我独立实现检索接口，并编写测试验证功能。")
        probe = event_of(socket, "question.done")
        assert probe["kind"] == "follow_up"
        answer(socket, probe, "我用同一组课程问题对比两版检索接口，并记录失败样例。")
        next_topic = event_of(socket, "question.done")
        assert next_topic["kind"] == "question"
        assert next_topic["text"] != probe["text"]

        async def inspect():
            async with async_session() as db:
                turn = await db.get(InterviewTurn, receipt["candidate_turn_id"])
                interview = await db.get(Interview, iid)
                return turn.judge, interview.engine_checkpoint["progress"]

        judgement, progress = client.portal.call(inspect)
        assert judgement["degraded"] is True
        assert judgement["error"]["code"] == "MODEL_TIMEOUT"
        assert judgement["error"]["elapsed_ms"] >= 0
        assert "candidate_text" not in judgement["error"]
        assert not progress["topics"]["t1"]["assessable"]
        assert progress["no_progress_count"] == 0
        assert client.get(f"/api/v1/interviews/{iid}").json()["coverage_summary"]["ratio"] == 0


def test_report_stale_revision_and_malformed_model_output(client, monkeypatch):
    from app.integrations.llm.gateway import Gateway
    from app.modules.reports.service import generate_report

    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我是应届生，完成了课程项目。")
        q = event_of(socket, "question.done")
        answer(socket, q, "我独立实现接口并通过测试验证。")
        q = event_of(socket, "question.done")
        send(socket, "session.end")
        event_of(socket, "session.completed")
    original = Gateway.json
    calls = {"count": 0}

    async def malformed(self, config, task, payload, **options):
        if task == "reporter":
            calls["count"] += 1
            return {"assessments": "invalid list", "next_steps": [{"topic_ids": [None]}]}
        return await original(self, config, task, payload, **options)

    monkeypatch.setattr(Gateway, "json", malformed)
    client.portal.call(generate_report, iid, 99)
    assert calls["count"] == 0
    client.portal.call(generate_report, iid, 1)
    report = client.get(f"/api/v1/interviews/{iid}/report").json()
    assert report["status"] == "failed"
    assert calls["count"] == 2
    assert report["error_message"] == "模型返回的报告格式不符合要求，请更换模型后重试"


def test_awaiting_answer_timeout_skips_without_manufactured_evidence(client):
    from datetime import timedelta

    from app.core.database import async_session
    from app.core.security import utcnow
    from app.model_registry import Interview
    from app.modules.interviews.service import check_session_boundary

    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        event_of(socket, "question.done")

        async def move_clock():
            async with async_session() as db:
                interview = await db.get(Interview, iid)
                cp = dict(interview.engine_checkpoint)
                cp["awaiting_at"] = (utcnow() - timedelta(seconds=125)).isoformat()
                interview.engine_checkpoint = cp
                await db.commit()

        client.portal.call(move_clock)
        client.portal.call(check_session_boundary, iid)
        timeout = socket.receive_json()
        while timeout["type"] not in ("error", "session.snapshot"):
            timeout = socket.receive_json()
        assert timeout["type"] == "error" and timeout["data"]["code"] == "ANSWER_TIMEOUT"
        event_of(socket, "question.done")
        info = client.get(f"/api/v1/interviews/{iid}").json()
        assert info["coverage_summary"]["ratio"] == 0
    transcript = client.get(f"/api/v1/interviews/{iid}/transcript").json()["items"]
    assert any(t["kind"] == "no_input" for t in transcript)
    assert not any(t["kind"] == "answer" and t["role"] == "candidate" for t in transcript)


def test_report_network_retry_reuses_revision_and_does_not_loop_forever(client, monkeypatch):
    from app.core.errors import AppError
    from app.integrations.llm.gateway import Gateway
    from app.modules.reports.service import generate_report

    original = Gateway.json
    calls = {"count": 0}

    async def fail_report_once(self, config, task, payload, **options):
        if task == "reporter":
            calls["count"] += 1
            if calls["count"] == 1:
                raise AppError(504, "MODEL_TIMEOUT", "模型超时")
        return await original(self, config, task, payload, **options)

    monkeypatch.setattr(Gateway, "json", fail_report_once)
    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        answer(socket, q, "我完成过课程项目。")
        q = event_of(socket, "question.done")
        answer(socket, q, "我负责实现接口，并编写测试确认结果。")
        event_of(socket, "question.done")
        send(socket, "session.end")
        event_of(socket, "session.completed")
    client.portal.call(generate_report, iid)
    data = client.get(f"/api/v1/interviews/{iid}/report").json()
    assert data["status"] == "ready"
    assert data["report_scope"] == "partial"
    assert data["overall_score"] is None
    assert data["revision"] == 1
    assert calls["count"] == 2


def test_audio_is_bound_to_committed_candidate_turn_and_honors_save_switch(client):
    import io
    import wave

    from sqlalchemy import select

    from app.core.database import async_session
    from app.model_registry import User

    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start", {"save_audio": True, "answer_mode": "voice"})
        q = event_of(socket, "question.done")
        _, receipt = answer(socket, q, "我实现了课程项目接口并通过测试确认功能。")
        event_of(socket, "question.done")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b"\0\0" * 1600)
        payload = buffer.getvalue()
        foreign = client.put(
            f"/api/v1/interviews/{iid}/turns/{q['turn_id']}/audio",
            content=payload,
            headers={"content-type": "audio/wav"},
        )
        assert foreign.status_code == 404
        path = f"/api/v1/interviews/{iid}/turns/{receipt['candidate_turn_id']}/audio"
        first = client.put(path, content=payload, headers={"content-type": "audio/wav"})
        assert first.status_code == 200, first.text
        assert (
            client.put(path, content=payload, headers={"content-type": "audio/wav"}).status_code
            == 200
        )
        assert client.get(path).content == payload

        async def disable():
            async with async_session() as db:
                user = await db.scalar(select(User))
                user.settings = {**user.settings, "save_audio": False}
                await db.commit()

        client.portal.call(disable)
        assert (
            client.put(path, content=payload, headers={"content-type": "audio/wav"}).status_code
            == 409
        )


def test_oversized_wav_duration_is_rejected_even_if_client_claims_short_answer(client):
    import io
    import wave

    iid = create_ready(client)
    ticket = client.post(f"/api/v1/interviews/{iid}/ws-ticket", json={}).json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}?ticket={ticket}") as socket:
        event_of(socket, "session.snapshot")
        send(socket, "session.start")
        q = event_of(socket, "question.done")
        _, receipt = answer(socket, q, "我实现课程接口并测试。")
        event_of(socket, "question.done")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16)
            wav.writeframes(b"\0\0" * 16 * 241)
        response = client.put(
            f"/api/v1/interviews/{iid}/turns/{receipt['candidate_turn_id']}/audio",
            content=buffer.getvalue(),
            headers={"content-type": "audio/wav"},
        )
        assert response.status_code == 422
