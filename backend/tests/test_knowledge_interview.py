import copy

import pytest
from sqlalchemy import select

from app.modules.interviews.domain.grounding import (
    build_source_catalog,
    grounded_plan_example,
    validate_plan_grounding,
)
from app.modules.interviews.domain.knowledge import apply_knowledge_plan, knowledge_context
from app.modules.interviews.domain.rules import build_plan, validate_plan


def snapshot():
    return {
        "version": "knowledge_v1",
        "knowledge_bases": [{"id": "kb", "name": "数据库", "role": "backend"}],
        "chunks": [{"chunk_id": "chunk", "text": "事务隔离影响并发读取。", "title": "事务"}],
        "questions": [
            {
                "id": "question", "version": 2, "question_type": "knowledge",
                "question": "事务隔离会怎样影响并发读取？",
                "reference_answer": "只供评估模型读取的参考答案",
                "key_points": ["隔离级别和读取一致性"],
                "scoring_rubric": ["说明适用的隔离级别"],
                "follow_ups": ["怎样验证读取到的数据符合预期？"],
                "source_refs": [{"chunk_id": "chunk", "quote": "事务隔离影响并发读取。"}],
            }
        ],
    }


def plan():
    catalog = build_source_catalog({"title": "后端开发", "jd_text": "掌握数据库事务与接口设计"})
    return grounded_plan_example(build_plan("professional", 15, "standard", "后端开发", ["SQL"]), catalog), catalog


def test_active_bank_question_keeps_interview_budget_and_evidence_contract():
    original, catalog = plan()
    before = copy.deepcopy(original)
    knowledge = snapshot()
    result = apply_knowledge_plan(original, knowledge)
    assert original == before
    selected = next(t for t in result["topics"] if t.get("bank_question_id"))
    assert selected["seed_question"] == knowledge["questions"][0]["question"]
    assert selected["candidate_refs"] == []
    assert selected["assessment_point_ids"] == next(t for t in before["topics"] if t["id"] == selected["id"])["assessment_point_ids"]
    assert "reference_answer" not in selected
    assert "只供评估" not in str(result)
    assert sum(t["time_budget_sec"] for t in result["topics"]) == sum(t["time_budget_sec"] for t in before["topics"])
    validate_plan(result, "professional", 15, "standard")
    validate_plan_grounding(result, catalog)


def test_scoped_context_does_not_treat_reference_as_candidate_evidence():
    knowledge = snapshot()
    selected = {"bank_question_id": "question"}
    context = knowledge_context(knowledge, selected)
    assert context["question_reference"]["reference_answer"] == "只供评估模型读取的参考答案"
    assert context["sources"][0]["chunk_id"] == "chunk"
    assert "候选人" in context["instruction"]
    assert knowledge_context(knowledge, {"type": "project_deep_dive"})["question_reference"] is None
    context["sources"][0]["text"] = "changed"
    assert knowledge["chunks"][0]["text"] == "事务隔离影响并发读取。"


def test_scenario_question_does_not_replace_project_or_knowledge_topic():
    original, _ = plan()
    knowledge = snapshot()
    knowledge["questions"][0].update(question_type="scenario", question="假设库存扣减后请求超时，你会怎样处理重试？")
    result = apply_knowledge_plan(original, knowledge)
    changed = [t for t in result["topics"] if t.get("bank_question_id")]
    assert len(changed) == 1 and changed[0]["type"] == "scenario"
    assert "task" not in changed[0]
    assert all(t["seed_question"] == old["seed_question"] for t, old in zip(result["topics"], original["topics"], strict=True) if t["type"] != "scenario")


def test_bank_practice_preserves_the_selected_subject():
    from app.modules.interviews.domain.focused_practice import practice_plan

    original, _ = plan()
    selected = apply_knowledge_plan(original, snapshot())
    topic = next(t for t in selected["topics"] if t.get("bank_question_id"))
    # A historical mapping must not turn this transaction topic into Python syntax.
    topic["capability_ids"] = ["language"]
    practice = practice_plan(selected, {"kind": "improvement", "topic_ids": [topic["id"]], "gap": "需要解释隔离级别", "success_criteria": ["说明读取可见性"]}, 5)
    assert "事务隔离" in practice["topics"][0]["seed_question"]


@pytest.mark.asyncio
async def test_library_question_reaches_real_interview_and_keeps_frozen_sources(client, db, admin, monkeypatch):
    from app.core.security import utcnow, uuid7
    from app.integrations.llm.gateway import Gateway
    from app.model_registry import Interview, InterviewTurn, ModelAssignment, ModelConfig
    from app.modules.interviews.service import generate_pending, prepare_interview

    model = ModelConfig(id=uuid7(), name="知识面试测试", preset="mock", model="mock-model", base_url="http://localhost/mock", created_by=admin["id"], last_test={"ok": True})
    db.add(model)
    await db.flush()
    db.add(ModelAssignment(task="default", model_config_id=model.id))
    await db.commit()
    kb = (await client.post("/api/v1/knowledge-bases", json={"name": "并发与事务", "role": "backend"})).json()
    document = (await client.post(f"/api/v1/knowledge-bases/{kb['id']}/texts", json={"title": "事务资料", "content": "事务隔离规定并发访问的可见性，应用需要根据实际数据库版本确定读取行为。"})).json()
    detail = (await client.get(f"/api/v1/knowledge-documents/{document['id']}")).json()
    question = (await client.post(f"/api/v1/knowledge-bases/{kb['id']}/questions", json={
        "question": "事务隔离会怎样影响并发读取？", "reference_answer": "参考答案仅供会后评价使用",
        "key_points": ["读取可见性"], "scoring_rubric": ["说明适用的隔离级别"], "follow_ups": ["怎样验证读取行为？"],
        "source_refs": [{"chunk_id": detail["chunks"][0]["id"], "quote": "事务隔离规定并发访问的可见性"}], "status": "active",
    })).json()
    positions = (await client.get("/api/v1/positions")).json()["items"]
    position = next(p for p in positions if p["category"] == "后端")
    target = (await client.post("/api/v1/job-targets", json={"position_id": position["id"]})).json()
    request = {"job_target_id": target["id"], "recruitment_stage": "campus", "type": "professional", "duration_min": 15, "answer_mode": "text", "knowledge_base_ids": [kb["id"]], "use_question_bank": True}
    created = await client.post("/api/v1/interviews", json=request)
    assert created.status_code == 201, created.text
    iid = created.json()["id"]
    assert created.json()["knowledge_base_names"] == ["并发与事务"]
    assert "参考答案" not in created.text
    await client.delete(f"/api/v1/knowledge-documents/{document['id']}")
    await prepare_interview(iid)
    interview = await db.get(Interview, iid)
    await db.refresh(interview)
    assert interview.status == "ready", interview.error_message
    topic = next(t for t in interview.outline["topics"] if t.get("bank_question_id") == question["id"])
    assert interview.input_snapshot["knowledge_snapshot"]["chunks"]
    interview.status = "in_progress"
    interview.started_at = utcnow()
    interview.engine_checkpoint = {**interview.engine_checkpoint, "pending_action": "interviewer", "pending_topic_id": topic["id"], "phase": "topics", "pending_generation": {"action": "question", "kind": "question", "topic": topic, "fallback": topic["seed_question"]}}
    await db.commit()
    async def forbidden_stream(*args, **kwargs):
        raise AssertionError("已审核的主问题不应被模型改写")
        yield ""
    monkeypatch.setattr(Gateway, "stream", forbidden_stream)
    await generate_pending(iid)
    asked = await db.scalar(select(InterviewTurn).where(InterviewTurn.interview_id == iid))
    assert asked.content == question["question"]
    await db.refresh(interview)
    assert interview.engine_checkpoint["turn_state"] == "awaiting_answer"
    assert asked.id in interview.engine_checkpoint["approved_turn_ids"]
    interview.status = "completed"
    await db.commit()
    rejected = await client.post("/api/v1/interviews", json=request)
    assert rejected.status_code == 422 and rejected.json()["error"]["code"] == "QUESTION_BANK_NOT_READY"


@pytest.mark.asyncio
async def test_personal_export_and_clear_include_knowledge(client, db, admin):
    import io
    import json
    import zipfile

    from app.model_registry import KnowledgeBase, KnowledgeDocument
    from app.modules.accounts.service import _clear_data, generate_export

    kb = (await client.post("/api/v1/knowledge-bases", json={"name": "个人学习资料"})).json()
    await client.post(f"/api/v1/knowledge-bases/{kb['id']}/texts", json={"title": "导出资料", "content": "这是一份应包含在个人数据导出中的知识资料，删除时也应同步移除。"})
    job = (await client.post("/api/v1/me/export")).json()
    await generate_export(job["id"])
    exported = (await client.get("/api/v1/me/export")).json()
    response = await client.get(exported["download_url"])
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        data = json.loads(archive.read("data.json"))
    assert data["knowledge_bases"][0]["name"] == "个人学习资料"
    assert data["knowledge_bases"][0]["documents"][0]["chunks"]
    await _clear_data(db, admin["id"])
    await db.commit()
    assert await db.scalar(select(KnowledgeBase.id)) is None
    assert await db.scalar(select(KnowledgeDocument.id)) is None
