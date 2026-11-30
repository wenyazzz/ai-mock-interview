"""Focused practice must exercise its target and preserve criterion-level evidence."""

import copy

import pytest
from sqlalchemy import select
from test_evidence_versions import saved_interview

from app.integrations.llm.gateway import Gateway
from app.model_registry import BackgroundJob, Interview, InterviewTurn, JobTarget, ReportSnapshot
from app.modules.interviews.domain.focused_practice import VARIANTS, practice_plan
from app.modules.interviews.domain.rules import build_plan, new_progress
from app.modules.interviews.domain.schemas import Practice
from app.modules.interviews.service import prepare_interview
from app.modules.reports.schemas import PracticeOutput, ReportCoverage
from app.modules.reports.service import focused_outcome, generate_report


@pytest.fixture
def source_plan():
    plan = build_plan("general", 15, "standard", "后端开发", ["SQL"])
    for topic, capabilities in zip(
        plan["topics"],
        [["data_access"], ["data_access", "concurrency"], ["debugging"], ["collaboration"]],
        strict=True,
    ):
        topic["capability_ids"] = capabilities
    return plan


def practice_target(**values):
    return {
        "kind": "coverage_gap",
        "topic_ids": [],
        "evidence_turn_ids": [],
        "gap": "本场未充分考察专业能力",
        "exercise": "通过另一道题解释判断依据。",
        "success_criteria": ["解释判断依据", "说明验证办法"],
        **values,
    }


@pytest.mark.parametrize("target_dimensions", [[], ["knowledge"]])
def test_empty_topic_ids_recover_the_target_dimension(source_plan, target_dimensions):
    plan = practice_plan(source_plan, practice_target(target_dimensions=target_dimensions), 5)
    topic = plan["topics"][0]
    assert topic["source_question"] == source_plan["topics"][1]["seed_question"]
    assert topic["target_dimensions"] == ["knowledge"]
    assert plan["assessment_plan"]["required_dimensions"] == ["knowledge"]
    assert {point["dimension"] for point in plan["assessment_plan"]["points"]} == {"knowledge"}
    assert plan["practice_target"]["target_dimensions"] == ["knowledge"]


def test_stale_or_mismatched_topic_ids_can_recover_by_dimension(source_plan):
    target = practice_target(topic_ids=["removed", source_plan["topics"][0]["id"]])
    plan = practice_plan(source_plan, target, 10)
    assert plan["topics"][0]["source_question"] == source_plan["topics"][1]["seed_question"]


def test_historical_gap_can_recover_multiple_dimensions(source_plan):
    target = practice_target(gap="本场未充分考察专业能力、岗位匹配")
    plan = practice_plan(source_plan, target, 5)
    assert plan["topics"][0]["source_question"] == source_plan["topics"][2]["seed_question"]
    assert set(plan["assessment_plan"]["required_dimensions"]) == {"knowledge", "motivation"}


def test_capability_target_controls_topic_and_variant(source_plan):
    target = practice_target(gap="并发任务取消后的处理", capability_ids=["concurrency"])
    plan = practice_plan(source_plan, target, 5)
    topic = plan["topics"][0]
    assert topic["source_question"] == source_plan["topics"][1]["seed_question"]
    assert topic["seed_question"] in VARIANTS["concurrency"]
    assert topic["capability_ids"] == ["concurrency"]


def test_capability_label_can_recover_an_empty_historical_target(source_plan):
    source_plan["capability_snapshot"] = {
        "capabilities": [{"id": "concurrency", "name": "并发与异步"}]
    }
    plan = practice_plan(source_plan, practice_target(gap="补充并发与异步的证据"), 5)
    assert plan["topics"][0]["capability_ids"] == ["concurrency"]
    assert plan["topics"][0]["seed_question"] in VARIANTS["concurrency"]


@pytest.mark.parametrize(
    "target",
    [
        practice_target(gap="待明确的目标"),
        practice_target(gap="待明确的目标", topic_ids=["deleted"]),
        practice_target(target_dimensions=["unknown_dimension"]),
        practice_target(gap="工具调用", capability_ids=["tool_use"]),
        practice_target(target_dimensions=["motivation"], capability_ids=["concurrency"]),
    ],
)
def test_unmatchable_targets_fail_instead_of_practising_the_first_topic(source_plan, target):
    with pytest.raises(ValueError, match="复练目标"):
        practice_plan(source_plan, target, 5)


def test_dimension_labels_without_assessment_points_are_not_coverage(source_plan):
    source_plan["topics"] = source_plan["topics"][:1]
    source_plan["topics"][0]["target_dimensions"].append("knowledge")
    with pytest.raises(ValueError, match="复练目标"):
        practice_plan(source_plan, practice_target(), 5)


@pytest.mark.parametrize("dimension", ["experience", "motivation"])
def test_non_technical_goals_keep_a_relevant_question(source_plan, dimension):
    target = practice_target(gap="补充目标证据", target_dimensions=[dimension])
    plan = practice_plan(source_plan, target, 5)
    topic = plan["topics"][0]
    assert topic["seed_question"] not in sum((list(items) for items in VARIANTS.values()), [])
    assert topic["target_dimensions"] == [dimension]


def test_legacy_knowledge_topic_without_capability_keeps_its_subject(source_plan):
    source_plan["topics"][1].pop("capability_ids")
    plan = practice_plan(source_plan, practice_target(), 5)
    assert "SQL" in plan["topics"][0]["seed_question"]


def test_explicit_improvement_keeps_variant_budget_and_source_immutable(source_plan):
    source = source_plan["topics"][1]
    source["task"] = {"code": "preset code"}
    source["candidate_refs"] = [{"source_id": "old_answer", "quote": "旧回答"}]
    target = practice_target(kind="improvement", topic_ids=[source["id"]], gap="说明事务边界")
    original_plan, original_target = copy.deepcopy(source_plan), copy.deepcopy(target)
    plan = practice_plan(source_plan, target, 5, "stable_nonce")
    assert plan == practice_plan(source_plan, target, 5, "stable_nonce")
    assert source_plan == original_plan and target == original_target
    topic = plan["topics"][0]
    assert topic["seed_question"] in VARIANTS["data_access"]
    assert topic["candidate_refs"] == [] and "task" not in topic
    assert not topic["depth_required"] and topic["max_follow_ups"] == 2
    assert topic["time_budget_sec"] + plan["closing_sec"] == 300


def test_practice_contract_preserves_optional_dimensions_and_old_steps():
    target = practice_target(target_dimensions=["knowledge"])
    assert PracticeOutput.model_validate(Practice.model_validate(target).model_dump()).model_dump()[
        "target_dimensions"
    ] == ["knowledge"]
    assert PracticeOutput.model_validate(practice_target()).model_dump()["target_dimensions"] == []
    assert ReportCoverage.model_validate({}).model_dump()["practice_assessments"] == []


@pytest.mark.parametrize("minutes", [5, 10])
def test_multidimensional_legacy_practice_preserves_required_task_material(minutes):
    from app.modules.interviews.domain.capabilities import build_capability_snapshot, enrich_plan

    snapshot = {
        "title": "Agent 开发工程师",
        "category": "Agent",
        "strategy_version": "technical_v3",
        "recruitment_stage": "internship",
    }
    snapshot["capability_snapshot"] = build_capability_snapshot(snapshot)
    source = enrich_plan(
        build_plan("general", 30, "standard", snapshot["title"], ["RAG"]), snapshot
    )
    original_task = next(topic["task"] for topic in source["topics"] if topic.get("task"))
    original_budget = original_task["budget_sec"]
    target = practice_target(gap="本场未充分考察专业能力、岗位匹配", topic_ids=[])
    plan = practice_plan(source, target, minutes)
    topic = plan["topics"][0]

    assert topic["seed_question"] == original_task["question"]
    assert topic["task"]["code"] == original_task["code"]
    assert topic["task"]["input_conditions"] == original_task["input_conditions"]
    assert 0 < topic["task"]["budget_sec"] <= topic["time_budget_sec"] - 60
    assert set(plan["assessment_plan"]["required_dimensions"]) == {"knowledge", "motivation"}
    assert original_task["budget_sec"] == original_budget


@pytest.mark.parametrize(
    ("current_turn_id", "asked", "turn_state"),
    [(None, False, "ai_speaking"), ("previous-question", False, "ai_speaking"),
     ("current-question", True, "waiting_model")],
)
async def test_task_cannot_be_edited_or_submitted_before_question_is_ready(
    client, db, admin, current_turn_id, asked, turn_state
):
    from app.core.errors import AppError
    from app.modules.interviews.service import handle_control, task_view

    interview, _, _ = await saved_interview(db, admin)
    plan = copy.deepcopy(interview.outline)
    topic = next(topic for topic in plan["topics"] if topic["type"] == "scenario")
    topic["task"] = {"id": "task", "version": "v1", "code": "result = retrieve(query)"}
    progress = new_progress(plan)
    progress["topics"][topic["id"]]["asked"] = asked
    interview.outline = plan
    interview.status = "in_progress"
    interview.engine_checkpoint = {
        "pending_topic_id": topic["id"],
        "current_turn_id": current_turn_id,
        "turn_state": turn_state,
        "session_version": 1,
        "progress": progress,
    }
    await db.commit()
    assert task_view(interview, interview.engine_checkpoint) is None
    with pytest.raises(AppError) as error:
        await handle_control(interview.id, {
            "action": "task_working", "question_turn_id": current_turn_id, "session_version": 1,
        }, "premature-task-edit")
    assert error.value.code == "INVALID_STATE"
    response = await client.post(
        f"/api/v1/interviews/{interview.id}/tasks/{topic['id']}/submissions",
        json={"client_submission_id": "premature-task-submit", "material_revision": "v1",
              "explanation": "还没有收到当前任务的问题"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVALID_STATE"


def test_criterion_feedback_keeps_missing_unknown_and_rejects_stale_evidence():
    answer = InterviewTurn(id="answer", role="candidate", kind="answer", content="先确认输入")
    answer.revision = 2
    entries = [
        {
            "criterion": "定位输入",
            "status": "met",
            "turn_id": "answer",
            "revision": 2,
            "quote": "先确认输入",
        },
        {
            "criterion": "验证边界",
            "status": "met",
            "turn_id": "answer",
            "revision": 1,
            "quote": "先确认输入",
        },
        {"criterion": "说明结果", "status": "unknown"},
    ]
    result = focused_outcome(
        {"practice_assessments": entries},
        [answer],
        ["定位输入", "验证边界", "说明结果", "补充依据"],
    )
    assert result["outcome"] == "insufficient_evidence"
    assert result["assessments"] == [
        entries[0],
        *[
            {
                "criterion": criterion,
                "status": "unknown",
                "turn_id": None,
                "revision": None,
                "quote": "",
            }
            for criterion in ("验证边界", "说明结果", "补充依据")
        ],
    ]


@pytest.mark.parametrize("role,kind", [("interviewer", "question"), ("candidate", "meta")])
def test_practice_success_requires_candidate_answer_evidence(role, kind):
    turn = InterviewTurn(id="turn", role=role, kind=kind, content="已验证")
    turn.revision = 1
    result = focused_outcome(
        {
            "practice_assessments": [
                {
                    "criterion": "验证边界",
                    "status": "met",
                    "turn_id": "turn",
                    "revision": 1,
                    "quote": "已验证",
                }
            ]
        },
        [turn],
        ["验证边界"],
    )
    assert result["outcome"] == "insufficient_evidence"
    assert result["assessments"][0]["status"] == "unknown"


async def assessed_answers(self, config, task, payload, **kwargs):
    answer = payload["answers"][0]
    return {
        "assessments": [
            {
                "point_id": point["id"],
                "turn_id": answer["id"],
                "revision": answer["revision"],
                "evidence_status": "sufficient",
                "quote": answer["content"],
                "reason": "存在具体行动",
                "score": 70,
            }
            for point in payload["points"]
        ],
    }


async def test_generated_coverage_gap_maps_to_its_missing_dimension(client, db, admin, monkeypatch):
    interview, _, _ = await saved_interview(db, admin)
    monkeypatch.setattr(Gateway, "json", assessed_answers)
    await generate_report(interview.id)
    response = await client.get(f"/api/v1/interviews/{interview.id}/report")
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["status"] == "ready"
    steps = [step for step in report["next_steps"] if step["kind"] == "coverage_gap"]
    assert len(steps) == 1
    assert steps[0].get("target_dimensions") == ["motivation"]
    assert set(steps[0]["topic_ids"]) == {
        topic["id"]
        for topic in interview.outline["topics"]
        if "motivation_core" in topic["assessment_point_ids"]
    }
    plan = practice_plan(interview.outline, steps[0], 5)
    assert plan["assessment_plan"]["required_dimensions"] == ["motivation"]


@pytest.mark.parametrize("supported", [True, False])
async def test_report_preserves_only_improvements_with_mapped_target_dimensions(
    client, db, admin, monkeypatch, supported
):
    interview, _, _ = await saved_interview(db, admin)

    async def evaluate(self, config, task, payload, **kwargs):
        result = await assessed_answers(self, config, task, payload, **kwargs)
        result["next_steps"] = [
            practice_target(
                kind="improvement",
                topic_ids=[payload["topic"]["id"]],
                target_dimensions=["logic"] if supported else ["motivation", "logic"],
                evidence_turn_ids=[payload["answers"][0]["id"]],
                gap="说明岗位匹配与逻辑结构",
            )
        ]
        return result

    monkeypatch.setattr(Gateway, "json", evaluate)
    await generate_report(interview.id)
    feedback = (await client.get(f"/api/v1/interviews/{interview.id}/report")).json()
    assert feedback["status"] == "ready"
    assert feedback["next_steps"]
    improvements = [step for step in feedback["next_steps"] if step["kind"] == "improvement"]
    assert len(improvements) == (2 if supported else 0)
    assert all(step["target_dimensions"] == ["logic"] for step in improvements)


async def test_report_separates_missing_dimensions_without_inventing_topic_coverage(
    client, db, admin, monkeypatch
):
    interview, _, _ = await saved_interview(db, admin)
    outline = copy.deepcopy(interview.outline)
    for topic in outline["topics"]:
        topic["assessment_point_ids"] = [
            point_id for point_id in topic["assessment_point_ids"] if point_id != "knowledge_core"
        ]
    interview.outline = outline
    await db.commit()

    async def insufficient(self, config, task, payload, **kwargs):
        return {"assessments": []}

    monkeypatch.setattr(Gateway, "json", insufficient)
    await generate_report(interview.id)
    feedback = (await client.get(f"/api/v1/interviews/{interview.id}/report")).json()
    assert feedback["status"] == "ready"
    steps = feedback["next_steps"]
    assert len(steps) == 3
    assert len({tuple(step["target_dimensions"]) for step in steps}) == 3
    for step in steps:
        assert step["target_dimensions"] != ["knowledge"]
        assert step["topic_ids"]
        plan = practice_plan(outline, step, 5)
        assert plan["assessment_plan"]["required_dimensions"] == step["target_dimensions"]
    assert any(gap["dimension"] == "knowledge" for gap in feedback["coverage"]["unresolved"])


@pytest.mark.parametrize("with_answer", [True, False])
async def test_focused_report_api_and_snapshot_keep_each_criterion(
    client, db, admin, monkeypatch, with_answer
):
    interview, answers, report = await saved_interview(db, admin)
    target = practice_target(topic_ids=[interview.outline["topics"][0]["id"]], gap="补充个人行动")
    plan = practice_plan(interview.outline, target, 5)
    interview.outline = plan
    interview.assessment_plan = plan["assessment_plan"]
    interview.input_snapshot = {"session_kind": "focused_practice", "practice_target": target}
    interview.end_reason = "practice_completed" if with_answer else "user_end"
    interview.engine_checkpoint = {"progress": new_progress(plan)}
    if with_answer:
        answers[0].topic_id = plan["topics"][0]["id"]
    await db.commit()

    async def evaluate(self, config, task, payload, **kwargs):
        result = await assessed_answers(self, config, task, payload, **kwargs)
        answer = payload["answers"][0]
        result["practice_assessments"] = [
            {
                "criterion": target["success_criteria"][0],
                "status": "not_met",
                "turn_id": answer["id"],
                "revision": answer["revision"],
                "quote": answer["content"],
            },
            {"criterion": target["success_criteria"][1], "status": "unknown"},
        ]
        return result

    monkeypatch.setattr(Gateway, "json", evaluate)
    await generate_report(interview.id)
    response = await client.get(f"/api/v1/interviews/{interview.id}/report")
    assert response.status_code == 200, response.text
    feedback = response.json()
    assert feedback["status"] == "ready"
    assert feedback["overall_score"] is None and feedback["grade"] is None
    assert feedback["practice_outcome"] == (
        "needs_practice" if with_answer else "insufficient_evidence"
    )
    assessments = feedback["coverage"].get("practice_assessments", [])
    assert [entry["criterion"] for entry in assessments] == target["success_criteria"]
    assert [entry["status"] for entry in assessments] == [
        "not_met" if with_answer else "unknown",
        "unknown",
    ]
    if with_answer:
        assert assessments[0]["turn_id"] == answers[0].id
        assert assessments[0]["revision"] == 1
        assert assessments[0]["quote"] == answers[0].content
    snapshot = await db.scalar(select(ReportSnapshot).where(ReportSnapshot.report_id == report.id))
    assert snapshot.payload["coverage"]["practice_assessments"] == assessments
    next_step = feedback["next_steps"][0]
    assert next_step["topic_ids"] == ["practice_1"]
    assert practice_plan(plan, next_step, 5)["session_kind"] == "focused_practice"


async def saved_practice_source(client, db, admin, target):
    interview, _, report = await saved_interview(db, admin)
    job = JobTarget(user_id=admin["id"], title="后端开发")
    db.add(job)
    await db.flush()
    interview.job_target_id = job.id
    report.status = "ready"
    report.next_steps = [target]
    await db.commit()
    response = await client.post(
        "/api/v1/model-configs",
        json={
            "name": "复练测试模型",
            "preset": "mock",
            "base_url": "http://localhost:9999/v1",
            "model": "mock-model",
            "api_key": "",
        },
    )
    assert response.status_code == 201, response.text
    config_id = response.json()["id"]
    tested = await client.post("/api/v1/model-configs/test", json={"id": config_id})
    assert tested.json()["ok"]
    assigned = await client.put(
        "/api/v1/model-assignments", json={"assignments": {"default": config_id}}
    )
    assert assigned.status_code == 200, assigned.text
    return interview, {
        "job_target_id": job.id,
        "recruitment_stage": "campus",
        "type": "general",
        "duration_min": 5,
        "answer_mode": "text",
        "session_kind": "focused_practice",
        "source_report_id": report.id,
        "practice_target_index": 0,
    }


@pytest.mark.parametrize(
    "target",
    [
        practice_target(gap="待明确的目标", topic_ids=["deleted"]),
        practice_target(target_dimensions=["unsupported_dimension"]),
    ],
)
async def test_create_rejects_unmatched_target_before_persisting_session_or_job(
    client, db, admin, target
):
    interview, body = await saved_practice_source(client, db, admin, target)
    previous_jobs = list(await db.scalars(select(BackgroundJob.id)))
    response = await client.post("/api/v1/interviews", json=body)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "PRACTICE_NOT_READY"
    assert "复练目标" in response.json()["error"]["message"]
    assert "检查模型设置" not in response.json()["error"]["message"]
    assert list(await db.scalars(select(Interview.id))) == [interview.id]
    assert list(await db.scalars(select(BackgroundJob.id))) == previous_jobs


async def test_create_recovers_historical_dimension_before_preparing(client, db, admin):
    interview, body = await saved_practice_source(client, db, admin, practice_target())
    response = await client.post("/api/v1/interviews", json=body)
    assert response.status_code == 201, response.text
    practice_id = response.json()["id"]
    await prepare_interview(practice_id)
    practice = await db.get(Interview, practice_id)
    assert practice.status == "ready"
    assert practice.input_snapshot["practice_target"]["target_dimensions"] == ["knowledge"]
    assert practice.outline["assessment_plan"]["required_dimensions"] == ["knowledge"]
    assert (
        practice.outline["topics"][0]["source_question"]
        == interview.outline["topics"][1]["seed_question"]
    )
