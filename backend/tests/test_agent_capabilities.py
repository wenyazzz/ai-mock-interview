import copy

import pytest
from test_interview_flow import client as flow_client
from test_interview_flow import create_ready

from app.core.database import async_session
from app.model_registry import Interview
from app.modules.interviews import service as interviews
from app.modules.interviews.domain.capabilities import build_capability_snapshot, enrich_plan
from app.modules.interviews.domain.grounding import build_source_catalog
from app.modules.interviews.domain.rules import build_plan, validate_plan

client = flow_client


@pytest.mark.parametrize(
    "fields",
    [
        {"category": "Agent"},
        {"position": {"category": "Agent"}},
        {"category": "其他", "position": {"category": "Agent"}},
        *({"jd_text": f"熟悉 {signal} 开发。"} for signal in
          ("Agent", "RAG", "MCP", "工具调用", "上下文工程", "知识库")),
        {"position": {"skills": ["RAG"]}},
        {"job_parsed": {"skills": ["MCP"]}},
        {"skills": ["上下文工程"]},
        {"source_catalog": [{"id": "jd:0", "kind": "jd", "text": "企业知识库"}]},
    ],
)
def test_agent_cards_survive_title_changes(fields):
    snapshots = [build_capability_snapshot({**fields, "title": title}) for title in
                 ("Agent 开发工程师", "应用开发实习生", "后端开发工程师")]
    assert all(snapshot["role"] == "agent" for snapshot in snapshots)
    assert snapshots[0]["knowledge_cards"]
    assert all(snapshot["knowledge_cards"] == snapshots[0]["knowledge_cards"]
               for snapshot in snapshots)
    assert all(card["role"] == "agent" for card in snapshots[0]["knowledge_cards"])


@pytest.mark.parametrize("category,role", [("后端", "backend"), ("前端", "general"),
                                         ("算法", "general"), ("具身智能", "general")])
@pytest.mark.parametrize("nested", [False, True])
def test_explicit_category_precedes_agent_keywords(category, role, nested):
    fields = {"position": {"category": category}} if nested else {"category": category}
    snapshot = build_capability_snapshot({
        **fields, "title": "Agent 平台工程师", "jd_text": "熟悉 RAG、MCP 和工具调用。",
    })
    assert snapshot["role"] == role
    assert all(card["role"] != "agent" for card in snapshot["knowledge_cards"])


def test_generic_tools_and_candidate_skills_do_not_classify_agent_role():
    snapshot = build_capability_snapshot({
        "title": "后端工程师", "category": "其他", "jd_text": "熟悉测试工具和数据库。",
        "resume": {"skills": ["Agent", "RAG"]},
        "source_catalog": [{"id": "resume:skills", "kind": "resume", "text": "Agent RAG"}],
    })
    assert snapshot["role"] == "backend"


@pytest.mark.parametrize("with_catalog", [False, True])
def test_bonus_sections_and_alternative_requirements_preserve_scope(with_catalog):
    alternative = "具备工具调用、MCP 工具接入、多 Agent 协作或上下文工程中至少一项开发实践"
    bonus = "有企业知识库或 RAG 应用落地经验，并根据用户反馈改进过检索或问答效果者优先"
    snapshot = {"title": "开发实习生", "category": "Agent", "jd_text": (
        f"任职要求\n熟悉 Python。\n{alternative}。\n"
        f"加分项\n{bonus}。\n熟悉 SQL、Redis，能用于数据处理。\n"
        "岗位职责\n参与接口设计。\n任职要求\n必须掌握异步并发。"
    )}
    if with_catalog:
        snapshot["source_catalog"] = build_source_catalog(snapshot)
    capabilities = {item["id"]: item for item in build_capability_snapshot(snapshot)["capabilities"]}
    assert "collaboration" not in capabilities
    alternatives = [requirement for capability in capabilities.values()
                    for requirement in capability["requirements"]
                    if requirement["quote"] == alternative]
    assert len(alternatives) >= 2
    assert all(item["importance"] == "unclassified" for item in alternatives)
    assert len({item["requirement_group"] for item in alternatives}) == 1
    assert all(item["selection"] == {"mode": "any", "min_count": 1, "importance": "required"}
               for item in alternatives)
    context = capabilities["context_state"]["requirements"]
    assert any(item["quote"] == bonus and item["importance"] == "preferred" for item in context)
    assert capabilities["data_access"]["importance"] == "preferred"
    assert capabilities["api_design"]["importance"] == "unclassified"
    assert capabilities["concurrency"]["importance"] == "required"


@pytest.mark.parametrize("technical", ["多 Agent 协作", "多智能体协作", "Multi-Agent 协作",
                                      "Agent 间协作", "Agent 团队协作"])
def test_agent_collaboration_does_not_become_interpersonal_requirement(technical):
    snapshot = {"category": "Agent", "jd_text": f"必须熟悉{technical}。"}
    capabilities = build_capability_snapshot(snapshot)["capabilities"]
    assert not any(item["id"] == "collaboration" for item in capabilities)
    snapshot["jd_text"] += "必须与产品团队沟通协作。"
    collaboration = next(item for item in build_capability_snapshot(snapshot)["capabilities"]
                         if item["id"] == "collaboration")
    assert collaboration["importance"] == "required"
    assert [item["quote"] for item in collaboration["requirements"]] == ["必须与产品团队沟通协作"]


def test_independent_required_and_bonus_clauses_keep_their_own_levels():
    snapshot = build_capability_snapshot({
        "title": "后端", "jd_text": "必须掌握 SQL，Redis 经验优先；熟悉异步并发。",
    })
    data = next(item for item in snapshot["capabilities"] if item["id"] == "data_access")
    assert data["importance"] == "required"
    assert [(item["quote"], item["importance"]) for item in data["requirements"]] == [
        ("必须掌握 SQL", "required"), ("Redis 经验优先", "preferred"),
    ]


def test_bonus_alternatives_remain_preferred_as_a_group():
    snapshot = build_capability_snapshot({
        "category": "Agent", "jd_text": "加分项\n熟悉工具调用或上下文工程中至少一项。",
    })
    requirements = [requirement for capability in snapshot["capabilities"]
                    for requirement in capability["requirements"]]
    assert requirements
    assert all(item["importance"] == "preferred" for item in requirements)
    assert all(item["selection"]["importance"] == "preferred" for item in requirements)


@pytest.mark.parametrize("duration", [15, 30, 45])
@pytest.mark.parametrize("role", ["agent", "backend"])
@pytest.mark.parametrize("stage", ["internship", "campus"])
def test_role_specific_tasks_fit_professional_budget(duration, role, stage):
    snapshot = {"title": "开发实习生", "category": "Agent" if role == "agent" else "后端",
                "strategy_version": "technical_v3", "type": "professional",
                "duration_min": duration, "recruitment_stage": stage}
    original = build_plan("professional", duration, "standard", snapshot["title"], ["Python"])
    before = copy.deepcopy(original)
    plan = enrich_plan(original, snapshot)
    validate_plan(plan, "professional", duration, "standard")
    assert original == before
    tasks = [topic for topic in plan["topics"] if topic.get("task")]
    assert len(tasks) == (duration >= 30)
    if not tasks:
        return
    topic = tasks[0]
    task = topic["task"]
    assert task.get("role", "backend") == role
    assert task["execution_status"] == "not_executed"
    assert task["state"] == "presented"
    assert 300 <= task["budget_sec"] <= min(480, topic["time_budget_sec"] - 60)
    assert all(task[field] for field in ("code", "context", "input_conditions", "constraints",
                                         "reference_analysis", "follow_up_directions"))
    assert stage in task["stages"]
    assert set(topic["knowledge_card_ids"]) <= {
        card["id"] for card in plan["capability_snapshot"]["knowledge_cards"]
    }
    if role == "agent":
        assert {"tool_use", "context_state"} & set(task["capability_ids"])
        assert topic["knowledge_card_ids"]
    else:
        assert task["id"] == "cache_failure"


@pytest.mark.parametrize("duration", [30, 45])
def test_renamed_agent_job_reaches_task_in_mock_session(client, duration):
    previous_id = create_ready(client)
    assert client.post(f"/api/v1/interviews/{previous_id}/cancel").status_code == 200
    positions = client.get("/api/v1/positions").json()["items"]
    position = next(item for item in positions if item["category"] == "Agent")
    job = client.post("/api/v1/job-targets", json={
        "position_id": position["id"], "title": "应用开发实习生",
    })
    assert job.status_code == 201, job.text
    response = client.post("/api/v1/interviews", json={
        "job_target_id": job.json()["id"], "recruitment_stage": "campus",
        "type": "professional", "duration_min": duration, "answer_mode": "text",
    })
    assert response.status_code == 201, response.text
    identifier = response.json()["id"]
    client.portal.call(interviews.prepare_interview, identifier)
    assert client.get(f"/api/v1/interviews/{identifier}").json()["status"] == "ready"
    client.portal.call(interviews.start_session, identifier)

    async def show_task():
        async with async_session() as db:
            interview = await db.get(Interview, identifier)
            assert interview.input_snapshot["title"] == "应用开发实习生"
            assert interview.outline["capability_snapshot"]["role"] == "agent"
            topic = next(topic for topic in interview.outline["topics"] if topic.get("task"))
            checkpoint = copy.deepcopy(interview.engine_checkpoint)
            checkpoint.update(phase="topics", pending_topic_id=topic["id"],
                              topic_index=interview.outline["topics"].index(topic))
            await interviews.question(db, interview, checkpoint, topic["seed_question"], "question", topic["id"])
            await db.commit()

    client.portal.call(show_task)
    task = client.portal.call(interviews.snapshot, identifier)["current_task"]
    assert task["state"] == "presented"
    assert task["material"]["id"] == "enterprise_rag_citations"
    assert "reference_analysis" not in task["material"]
    assert task["material"]["code"]
