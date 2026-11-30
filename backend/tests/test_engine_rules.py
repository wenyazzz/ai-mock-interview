"""Evidence rules: independent topics, genuine references and missing evidence."""

import copy

import pytest

from app.modules.interviews.domain.rules import (
    build_plan,
    completion_check,
    new_progress,
    record_assessments,
    report_scope,
    validate_plan,
)
from app.modules.interviews.domain.schemas import Judgement, Outline, Probe


def test_self_intro_and_same_project_followups_cannot_unlock_full_report():
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    state = new_progress(plan)
    topic = next(t for t in plan["topics"] if t["type"] == "project_deep_dive")
    for i in range(4):
        record_assessments(
            state,
            plan,
            topic["id"],
            f"a{i}",
            "我负责实现，比较了两种方案。",
            [
                {
                    "point_id": p,
                    "quote": "我负责实现，比较了两种方案。",
                    "reason": "说明了个人贡献",
                    "evidence_status": "sufficient",
                }
                for p in topic["assessment_point_ids"]
            ],
            is_follow_up=i > 0,
        )
    check = completion_check(plan, state)
    assert check["assessable_topic_count"] == 1
    assert not check["complete"]
    assert report_scope(check, [True]) == "partial"


def test_wrong_but_explicit_answer_is_evidence_while_skip_is_not():
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    topic = next(t for t in plan["topics"] if t["type"] == "knowledge")
    point = topic["assessment_point_ids"][0]
    state = new_progress(plan)
    record_assessments(state, plan, topic["id"], "a1", "跳过", [], outcome="skipped")
    assert state["points"][point]["status"] == "insufficient"
    assert completion_check(plan, state)["sufficient_point_count"] == 0
    record_assessments(
        state,
        plan,
        topic["id"],
        "a2",
        "事务回滚永远不会丢数据。",
        [
            {
                "point_id": point,
                "quote": "事务回滚永远不会丢数据。",
                "reason": "给出了可判断的明确观点",
                "evidence_status": "sufficient",
            }
        ],
    )
    assert state["points"][point]["status"] == "sufficient"


def test_fabricated_or_foreign_quote_does_not_count():
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    topic = next(t for t in plan["topics"] if t["type"] == "knowledge")
    state = new_progress(plan)
    record_assessments(
        state,
        plan,
        topic["id"],
        "a1",
        "我不确定索引怎么实现。",
        [
            {
                "point_id": topic["assessment_point_ids"][0],
                "quote": "使用 B 树实现。",
                "reason": "了解原理",
                "evidence_status": "sufficient",
            },
            {
                "point_id": "unknown_point",
                "quote": "我不确定",
                "reason": "x",
                "evidence_status": "sufficient",
            },
        ],
    )
    assert completion_check(plan, state)["sufficient_point_count"] == 0


@pytest.mark.parametrize(
    "kind,duration,minimum",
    [
        ("general", 15, 4),
        ("general", 30, 6),
        ("general", 45, 8),
        ("professional", 15, 4),
        ("professional", 30, 5),
        ("professional", 45, 7),
        ("hr", 15, 3),
        ("hr", 30, 4),
        ("hr", 45, 5),
    ],
)
def test_plan_meets_structure_and_reachable_dimensions(kind, duration, minimum):
    plan = build_plan(kind, duration, "standard", "Agent 开发工程师", ["工具调用", "评测"])
    validate_plan(plan, kind, duration, "standard")
    assert len(plan["topics"]) == minimum
    assert ("knowledge" in plan["assessment_plan"]["required_dimensions"]) == (kind != "hr")
    assert (
        sum(t["time_budget_sec"] for t in plan["topics"])
        + plan["opening_sec"]
        + plan["closing_sec"]
        + plan["flexible_sec"]
        <= duration * 60
    )


@pytest.mark.parametrize("kind", ["general", "professional"])
@pytest.mark.parametrize("duration", [15, 30, 45])
def test_technical_interview_starts_with_project_before_knowledge_and_scenario(kind, duration):
    plan = build_plan(kind, duration, "standard", "后端开发工程师", ["MySQL", "Redis"])
    types = [topic["type"] for topic in plan["topics"]]

    assert plan["flow_version"] == "natural_v2"
    assert plan["assessment_plan"]["version"] == "plan_v2"
    assert types[0] == "project_deep_dive"
    assert types.index("project_deep_dive") < types.index("knowledge") < types.index("scenario")
    first_question = plan["topics"][0]["seed_question"]
    assert "解决什么问题" in first_question or "负责" in first_question
    assert "设计决策" not in first_question


@pytest.mark.parametrize("duration", [15, 30, 45])
def test_hr_interview_stays_on_experiences_motivation_and_plans(duration):
    plan = build_plan("hr", duration, "standard", "后端开发工程师", ["MySQL"])
    assert {topic["type"] for topic in plan["topics"]} <= {"motivation", "behavioral", "career"}
    assert "knowledge" not in plan["assessment_plan"]["required_dimensions"]


def test_probe_goals_are_separate_from_short_spoken_fallbacks():
    for kind in ("general", "professional", "hr"):
        plan = Outline.model_validate(
            build_plan(kind, 30, "standard", "后端开发工程师", ["MySQL", "Redis"])
        )
        for topic in plan.topics:
            fallbacks = [probe.fallback_question for probe in topic.probe_points]
            assert len(fallbacks) == len(set(fallbacks))
            for probe in topic.probe_points:
                assert probe.goal != probe.fallback_question
                assert "？" not in probe.goal
                assert 1 <= len(probe.fallback_question) <= 60
                assert probe.fallback_question.count("？") == 1


@pytest.mark.parametrize("bad_question", ["", "问" * 61, "你负责什么？怎么验证的？"])
def test_new_plan_requires_a_usable_single_question_fallback(bad_question):
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    plan["topics"][0]["probe_points"][0]["fallback_question"] = bad_question
    with pytest.raises(ValueError, match="备用追问"):
        validate_plan(plan, "general", 15, "standard")


def test_new_plan_rejects_duplicate_probe_ids_before_routing():
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    plan["topics"][0]["probe_points"][1]["id"] = "p1"
    with pytest.raises(ValueError, match="追问方向 ID"):
        validate_plan(plan, "general", 15, "standard")


@pytest.mark.parametrize("kind", ["general", "professional"])
def test_legacy_plans_keep_the_original_structure_and_evidence_requirements(kind):
    plan = copy.deepcopy(build_plan(kind, 15, "standard", "后端开发工程师", ["MySQL"]))
    plan.pop("flow_version", None)
    plan["assessment_plan"]["version"] = "plan_v1"
    omitted_type = "scenario" if kind == "general" else "project_deep_dive"
    plan["topics"] = [topic for topic in plan["topics"] if topic["type"] != omitted_type]
    for topic in plan["topics"]:
        for probe in topic["probe_points"]:
            probe.pop("fallback_question", None)
    plan = Outline.model_validate(plan).model_dump()

    validate_plan(plan, kind, 15, "standard")
    assert plan["flow_version"] == "legacy_v1"
    assert completion_check(plan, new_progress(plan))["min_topic_count"] == 3
    assert plan["assessment_plan"]["min_evidence_topics"]["logic"] == 2
    assert plan["assessment_plan"]["min_evidence_topics"]["communication"] == 2


def test_legacy_probe_without_fallback_remains_readable():
    probe = Probe.model_validate({"id": "p1", "goal": "为什么选择这个方案？"})
    assert probe.fallback_question == ""


def test_judge_probe_routing_fields_are_optional_for_existing_outputs():
    judgement = Judgement.model_validate({"assessments": []})
    assert judgement.addressed_probe_ids == []
    assert judgement.follow_up_probe_id == ""
    assert judgement.assessments == []


def test_judge_probe_routing_does_not_create_assessment_evidence():
    judgement = Judgement.model_validate(
        {"addressed_probe_ids": ["p1", "p2"], "follow_up_probe_id": "p3"}
    )
    assert judgement.addressed_probe_ids == ["p1", "p2"]
    assert judgement.follow_up_probe_id == "p3"
    assert judgement.assessments == []


def test_new_plan_rejects_knowledge_or_scenario_before_project():
    plan = build_plan("professional", 15, "standard", "后端开发工程师", ["MySQL"])
    plan["topics"] = plan["topics"][1:] + plan["topics"][:1]
    with pytest.raises(ValueError, match="从项目经历开始"):
        validate_plan(plan, "professional", 15, "standard")


@pytest.mark.parametrize(
    "kind,title,skills",
    [
        ("general", "后端开发工程师", ["MySQL"]),
        ("professional", "后端开发工程师", ["MySQL"]),
        ("professional", "Agent 开发工程师", ["工具调用"]),
        ("hr", "后端开发工程师", ["MySQL"]),
    ],
)
def test_long_interviews_have_distinct_main_questions_even_with_one_skill(kind, title, skills):
    plan = build_plan(kind, 45, "standard", title, skills)
    questions = [topic["seed_question"] for topic in plan["topics"]]
    assert len(questions) == len(set(questions))
    scenarios = [topic["seed_question"] for topic in plan["topics"] if topic["type"] == "scenario"]
    assert all("刚才的问题" not in question for question in scenarios)


def test_depth_needs_targeted_followup_and_judgable_answer():
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    state = new_progress(plan)
    topic = next(t for t in plan["topics"] if t["depth_required"])
    valid = [
        {
            "point_id": topic["assessment_point_ids"][0],
            "quote": "我负责缓存设计。",
            "reason": "描述了个人工作",
            "evidence_status": "sufficient",
        }
    ]
    record_assessments(state, plan, topic["id"], "a1", "我负责缓存设计。", valid)
    assert not state["topics"][topic["id"]]["depth_satisfied"]
    record_assessments(
        state, plan, topic["id"], "a2", "跳过", [], is_follow_up=True, outcome="skipped"
    )
    assert not state["topics"][topic["id"]]["depth_satisfied"]
    record_assessments(state, plan, topic["id"], "a3", "我负责缓存设计。", valid, is_follow_up=True)
    assert state["topics"][topic["id"]]["depth_satisfied"]


def test_high_topic_count_cannot_substitute_missing_topic_type():
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    state = new_progress(plan)
    for t in plan["topics"]:
        if t["type"] == "knowledge":
            continue
        entries = [
            {
                "point_id": p,
                "quote": "我负责实现并做过比较。",
                "reason": "相关依据",
                "evidence_status": "sufficient",
            }
            for p in t["assessment_point_ids"]
        ]
        record_assessments(
            state,
            plan,
            t["id"],
            f"{t['id']}_a",
            "我负责实现并做过比较。",
            entries,
            is_follow_up=True,
        )
    check = completion_check(plan, state)
    assert any(g["reason"] == "topic_type_missing" for g in check["unresolved"])
    assert not check["complete"]


def test_logic_only_followup_does_not_complete_experience_depth():
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    state = new_progress(plan)
    topic = next(t for t in plan["topics"] if t["depth_required"])
    record_assessments(
        state,
        plan,
        topic["id"],
        "a1",
        "先分析问题，再测试验证。",
        [
            {
                "point_id": "logic_core",
                "quote": "先分析问题，再测试验证。",
                "reason": "表达了推理顺序",
                "evidence_status": "sufficient",
            }
        ],
        is_follow_up=True,
    )
    assert not state["topics"][topic["id"]]["depth_satisfied"]


def test_replacement_question_cannot_reset_original_followup_budget():
    from app.modules.interviews.service import extra_topic

    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    progress = new_progress(plan)
    first = plan["topics"][0]
    progress["topics"][first["id"]].update(
        asked=True, follow_up_count=first["max_follow_ups"], started_elapsed_ms=10000
    )
    replacement = extra_topic(plan, progress, completion_check(plan, progress))
    assert replacement is not None
    assert replacement["replacement_of"] == first["id"]
    assert progress["topics"][replacement["id"]]["follow_up_count"] == first["max_follow_ups"]
    assert progress["topics"][replacement["id"]]["started_elapsed_ms"] == 10000
    assert not progress["topics"][replacement["id"]]["depth_satisfied"]
