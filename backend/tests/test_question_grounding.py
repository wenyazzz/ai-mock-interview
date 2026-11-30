"""Question premises must distinguish job requirements from candidate statements."""

import copy

import pytest

from app.modules.interviews.domain.grounding import (
    build_source_catalog,
    grounded_plan_example,
    question_basis,
    question_grounding_error,
    validate_plan_grounding,
)
from app.modules.interviews.domain.rules import build_plan
from app.modules.interviews.domain.schemas import Outline

SNAPSHOT = {
    "title": "Python Agent 实习生",
    "jd_text": "岗位要求\n熟悉 Python 和 Agent 工具集成。\n了解 Docker 优先。",
    "resume": {
        "projects": [
            {"name": "代码助手", "description": "实现模型接入，评测仍在进行。"},
            {"name": "课程平台", "description": "使用 MySQL 保存课程数据。"},
        ],
        "skills": ["Python", "MySQL"],
    },
}


def grounded_plan():
    catalog = build_source_catalog(SNAPSHOT)
    plan = grounded_plan_example(
        build_plan("general", 15, "standard", SNAPSHOT["title"], ["Python"]), catalog
    )
    return Outline.model_validate(plan).model_dump(), catalog


def test_grounded_plan_preserves_real_source_quotes_and_separate_projects():
    plan, catalog = grounded_plan()
    validate_plan_grounding(plan, catalog)
    assert plan["grounding_version"] == "sources_v1"
    assert all(
        t["question_goal"] and t["job_refs"] and t["evaluation_focus"] for t in plan["topics"]
    )
    assert plan["topics"][0]["candidate_refs"]
    assert {s.get("entity_id") for s in catalog if s["kind"] == "resume"} >= {
        "projects:0",
        "projects:1",
    }


@pytest.mark.parametrize(
    "invalid", ["unknown_source", "fabricated_quote", "jd_as_candidate", "mixed_projects"]
)
def test_preparation_rejects_invented_or_misassigned_candidate_evidence(invalid):
    plan, catalog = grounded_plan()
    project = plan["topics"][0]
    ref = project["candidate_refs"][0]
    if invalid == "unknown_source":
        ref["source_id"] = "resume:projects:99:name"
    elif invalid == "fabricated_quote":
        ref["quote"] = "已上线百万并发平台"
    elif invalid == "jd_as_candidate":
        ref.update(source_id="jd:1", quote="熟悉 Python 和 Agent 工具集成。")
    else:
        project["candidate_refs"].append(
            {"source_id": "resume:projects:1:description", "quote": "使用 MySQL 保存课程数据。"}
        )
    with pytest.raises(ValueError):
        validate_plan_grounding(plan, catalog)


def test_candidate_without_resume_gets_a_confirmation_before_project_specifics():
    snapshot = {"title": "Python 实习生", "jd_text": "掌握 Python。"}
    catalog = build_source_catalog(snapshot)
    plan = grounded_plan_example(
        build_plan("general", 15, "standard", snapshot["title"], ["Python"]), catalog
    )
    validate_plan_grounding(plan, catalog)
    assert plan["topics"][0]["candidate_refs"] == []
    basis = question_basis(
        plan["topics"][0],
        catalog,
        [
            {
                "id": "answer:a1",
                "kind": "answer",
                "text": "我做过课程资料检索助手。",
                "topic_id": None,
            },
        ],
        "question",
    )
    assert basis["candidate_refs"] == [
        {"source_id": "answer:a1", "quote": "我做过课程资料检索助手。"}
    ]


def test_question_guard_rejects_invented_scale_but_allows_hypothetical_scale():
    plan, catalog = grounded_plan()
    topic = plan["topics"][0]
    basis = question_basis(topic, catalog, [], "question")
    assert question_grounding_error("你这个项目上线后支撑了 100 万用户，怎样扩容？", basis, catalog)
    assert not question_grounding_error(
        "假设需要支持 100 个并发任务，你会先检查哪里？", basis, catalog
    )
    assert not question_grounding_error("Python 3 中的生成器怎样工作？", basis, catalog)
    assert question_grounding_error(
        "你这个项目已支持 100 万用户，如果响应慢了怎样排查？", basis, catalog
    )
    assert not question_grounding_error("你测试过 100 个并发任务吗？", basis, catalog)


def test_latest_answer_limits_completed_result_premises_without_erasing_other_work():
    plan, catalog = grounded_plan()
    latest = {
        "id": "answer:a2",
        "kind": "answer",
        "text": "模型适配完成了，但评测还没跑完。",
        "topic_id": "t1",
    }
    basis = question_basis(plan["topics"][0], catalog, [latest], "follow_up")
    assert basis["candidate_refs"][0]["source_id"] == "answer:a2"
    sources = catalog + [latest]
    assert question_grounding_error("最终评测提升了多少？", basis, sources)
    assert not question_grounding_error("目前你已经做过哪些验证？", basis, sources)
    assert not question_grounding_error("已经完成的模型适配是怎样验证的？", basis, sources)


def test_introduction_selecting_another_project_replaces_original_project_refs():
    plan, catalog = grounded_plan()
    introduction = {
        "id": "answer:a1",
        "kind": "answer",
        "topic_id": None,
        "text": "我主要介绍课程平台，我用 MySQL 保存课程数据。",
    }
    basis = question_basis(plan["topics"][0], catalog, [introduction], "question")
    assert any(ref["source_id"] == "resume:projects:1:name" for ref in basis["candidate_refs"])
    assert not any(
        ref["source_id"].startswith("resume:projects:0:") for ref in basis["candidate_refs"]
    )
    assert not question_grounding_error(
        "课程平台主要解决什么问题？", basis, catalog + [introduction]
    )


def test_unfinished_clarification_remains_available_after_a_later_short_answer():
    plan, catalog = grounded_plan()
    answers = [
        {"id": "answer:a2", "kind": "answer", "topic_id": "t1", "text": "评测还没跑完。"},
        {
            "id": "answer:a3",
            "kind": "answer",
            "topic_id": "t1",
            "text": "我用单元测试验证了模型适配。",
        },
    ]
    basis = question_basis(plan["topics"][0], catalog, answers, "follow_up")
    assert basis["candidate_refs"][0]["source_id"] == "answer:a3"
    assert question_grounding_error("最终评测提升了多少？", basis, catalog + answers)


def test_completed_unit_tests_do_not_override_unfinished_evaluation():
    plan, catalog = grounded_plan()
    answers = [
        {"id": "answer:a2", "kind": "answer", "topic_id": "t1", "text": "评测还没跑完。"},
        {"id": "answer:a3", "kind": "answer", "topic_id": "t1", "text": "单元测试完成了。"},
    ]
    basis = question_basis(plan["topics"][0], catalog, answers, "follow_up")
    assert question_grounding_error("最终评测提升了多少？", basis, catalog + answers)
    assert not question_grounding_error("单元测试验证了哪项功能？", basis, catalog + answers)


def test_explicit_project_title_requires_candidate_source():
    plan, catalog = grounded_plan()
    basis = question_basis(plan["topics"][0], catalog, [], "question")
    assert question_grounding_error("你做过的《智慧校园平台》主要解决什么问题？", basis, catalog)


def test_legacy_plan_is_readable_without_inventing_grounding():
    plan = Outline.model_validate(
        build_plan("general", 15, "standard", "后端", ["MySQL"])
    ).model_dump()
    original = copy.deepcopy(plan)
    validate_plan_grounding(plan, [])
    assert plan == original
    assert plan["grounding_version"] == "legacy"
