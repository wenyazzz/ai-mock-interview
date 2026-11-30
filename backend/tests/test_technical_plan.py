"""Behavior regressions for versioned planning, scope and evidence."""

import pytest

from app.modules.interviews.domain.capabilities import (
    build_capability_snapshot,
    enrich_plan,
    observe_capability_depth,
    project_memory,
    select_next_topic,
)
from app.modules.interviews.domain.grounding import (
    build_source_catalog,
    grounded_plan_example,
    question_basis,
)
from app.modules.interviews.domain.rules import (
    build_plan,
    completion_check,
    new_progress,
    record_assessments,
    validate_plan,
)


def technical_plan(kind="professional", duration=30):
    snapshot = {
        "strategy_version": "technical_v3", "title": "后端开发工程师",
        "jd_text": "要求掌握 PostgreSQL 事务；熟悉异步并发；Redis 为加分项。",
        "difficulty": "junior", "recruitment_stage": "campus",
    }
    snapshot["source_catalog"] = build_source_catalog(snapshot)
    snapshot["capability_snapshot"] = build_capability_snapshot(snapshot)
    return enrich_plan(build_plan(kind, duration, "standard", snapshot["title"], ["PostgreSQL", "异步并发", "接口设计"]), snapshot)


def test_jd_quotes_levels_and_defaults():
    snapshot = build_capability_snapshot({"title": "后端", "jd_text": "必须熟悉 SQL。异步经验优先。了解接口设计。"})
    capabilities = {item["id"]: item for item in snapshot["capabilities"]}
    assert capabilities["data_access"]["importance"] == "required"
    assert capabilities["concurrency"]["importance"] == "preferred"
    assert capabilities["api_design"]["importance"] == "unclassified"
    assert capabilities["validation"]["source_kind"] == "template_default"
    assert capabilities["data_access"]["source_refs"][0]["quote"] == "必须熟悉 SQL"
    assert len(snapshot["knowledge_cards"]) == 12
    assert snapshot["calibration"]["automatic_depth_enabled"] is False


def test_budget_totals_topic_minima_and_tasks():
    for kind in ("professional", "general"):
        for duration in (15, 30, 45):
            plan = technical_plan(kind, duration)
            validate_plan(plan, kind, duration, "standard")
            assert len(plan["topics"]) == sum(plan["topic_type_minima"].values())
            assert len([t for t in plan["topics"] if t.get("task")]) == (duration >= 30)
    changed = technical_plan()
    changed["topics"][0]["time_budget_sec"] += 1
    with pytest.raises(ValueError, match="快照"):
        validate_plan(changed, "professional", 30, "standard")


def test_selection_relates_to_answer_and_respects_closing_time():
    plan = technical_plan()
    state = new_progress(plan)
    first, _ = select_next_topic(plan, state, "异步并发", 1400)
    assert first["type"] == "project_deep_dive"
    state["topics"][first["id"]]["asked"] = True
    database, _ = select_next_topic(plan, state, "PostgreSQL 事务隔离", 1200)
    concurrency, reason = select_next_topic(plan, state, "异步并发中的协程调度", 1200)
    assert database["id"] != concurrency["id"]
    assert "异步" in reason["related_terms"]
    assert select_next_topic(plan, state, "异步并发中的协程调度", 1200)[0]["id"] == concurrency["id"]
    assert select_next_topic(plan, state, "", 10)[0] is None


def test_project_switch_avoids_mixed_facts():
    catalog = [
        {"id": "resume:projects:0:name", "entity_id": "projects:0", "text": "商城"},
        {"id": "resume:projects:1:name", "entity_id": "projects:1", "text": "知识库"},
    ]
    topic = {"id": "t1", "candidate_refs": [{"source_id": "resume:projects:0:name"}]}
    turns = [
        {"id": "a1", "role": "candidate", "topic_id": None, "content": "商城里我负责接口，尚未上线。"},
        {"id": "a2", "role": "candidate", "topic_id": "t1", "content": "我刚才说的是知识库，我负责检索。", "revision": 2},
        {"id": "a3", "role": "candidate", "topic_id": "t1", "content": "通过向量检索实现查询。"},
    ]
    memory = project_memory(turns, topic, catalog)
    assert memory["project_id"] == "projects:1"
    assert {fact["turn_id"] for fact in memory["facts"]} == {"a2", "a3"}
    assert memory["facts"][0]["revision"] == 2
    assert "responsibility" in memory["explained_goals"]


def test_project_switch_drops_previous_project_status_from_question_basis():
    catalog = build_source_catalog({"title": "后端", "resume": {"projects": [{"name": "商城"}, {"name": "知识库"}]}})
    plan = grounded_plan_example(build_plan("professional", 30, "standard", "后端", ["SQL"]), catalog)
    answers = [
        {"id": "answer:a1", "kind": "answer", "topic_id": "t1", "text": "商城的评测还没完成。"},
        {"id": "answer:a2", "kind": "answer", "topic_id": "t1", "text": "我接下来讲知识库。"},
        {"id": "answer:a3", "kind": "answer", "topic_id": "t1", "text": "这部分我做过验证。"},
    ]
    basis = question_basis(plan["topics"][0], catalog, answers, "follow_up")
    ids = {ref["source_id"] for ref in basis["candidate_refs"]}
    assert "answer:a1" not in ids
    assert "resume:projects:1:name" in ids
    assert "resume:projects:0:name" not in ids


def test_depth_requires_calibration_and_correctness():
    topic = {"id": "t1", "capability_ids": ["data_access"]}
    initial = {"data_access": {"current_depth": "concept", "observations": []}}
    correct = {"technical_correctness": "correct", "observed_depth": "boundary_validation"}
    assert observe_capability_depth(initial, topic, correct, "senior")["data_access"]["current_depth"] == "concept"
    calibration = {"status": "human_calibrated", "automatic_depth_enabled": True, "calibrated_capability_ids": ["data_access"]}
    question = {"primary_capability_id": "data_access", "actual_depth": "concept", "adapted": True}
    wrong = {**correct, "technical_correctness": "incorrect", "answer_quality": "good"}
    assert observe_capability_depth(initial, topic, wrong, "senior", calibration)["data_access"]["current_depth"] == "concept"
    assert observe_capability_depth(initial, topic, correct, "junior", calibration, question_record=question)["data_access"]["current_depth"] == "application"


def test_focused_completion_and_revision_evidence():
    plan = technical_plan()
    plan["session_kind"] = "focused_practice"
    plan["topics"] = plan["topics"][:1]
    state = new_progress(plan)
    topic = plan["topics"][0]
    state["topics"][topic["id"]]["answered_count"] = 1
    assert completion_check(plan, state)["complete"]
    state["topics"][topic["id"]]["clarification_pending"] = True
    assert not completion_check(plan, state)["complete"]
    entries = [{"point_id": topic["assessment_point_ids"][0], "quote": "我实现了缓存", "reason": "职责明确", "evidence_status": "sufficient", "revision": 2}]
    result = record_assessments(state, plan, topic["id"], "a1", "我实现了缓存", entries)
    assert result[0]["revision"] == 2
