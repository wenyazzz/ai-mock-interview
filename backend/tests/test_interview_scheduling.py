"""Pure in-memory scheduling: answerable questions must reach required evidence."""

import copy
from types import SimpleNamespace

import pytest

from app.model_registry import Interview, InterviewTurn, TelemetryEvent
from app.modules.interviews import service as interviews
from app.modules.interviews.domain.rules import build_plan, completion_check, new_progress


@pytest.mark.parametrize("kind", ["general", "professional"])
@pytest.mark.parametrize("persona", ["gentle", "standard"])
@pytest.mark.parametrize("project_background_only", [False, True])
async def test_clear_answers_without_optional_probe_ids_reach_job_motivation(
    monkeypatch, kind, persona, project_background_only
):
    plan = build_plan(kind, 15, persona, "后端开发工程师", ["MySQL"])
    interview = SimpleNamespace(
        id=f"memory-{kind}-{persona}",
        status="in_progress",
        deleted_at=None,
        resource_version=1,
        duration_min=15,
        recruitment_stage="campus",
        type=kind,
        persona=persona,
        difficulty="junior",
        input_snapshot={"title": "后端开发工程师", "source_catalog": []},
        outline=plan,
        assessment_plan=plan["assessment_plan"],
        model_routes_snapshot={"judge": {"model": "memory-judge"}},
        usage={},
        engine_checkpoint={
            "phase": "opening",
            "elapsed_ms": 0,
            "session_version": 1,
            "progress": new_progress(plan),
            "pending_action": None,
        },
    )
    opening = InterviewTurn(
        id="opening",
        interview_id=interview.id,
        seq=1,
        role="interviewer",
        kind="opening",
        content="请介绍一下与岗位相关的经历。",
        interrupted=False,
    )
    turns = {opening.id: opening}
    telemetry = {}
    generated_questions = []

    class MemorySession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, model, identifier):
            return interview if model is Interview else turns.get(identifier)

        async def scalar(self, query):
            return max(turn.seq for turn in turns.values())

        async def scalars(self, query):
            return SimpleNamespace(all=lambda: sorted(turns.values(), key=lambda turn: turn.seq))

        def add(self, value):
            if isinstance(value, InterviewTurn):
                value.interrupted = False
                turns[value.id] = value
            elif isinstance(value, TelemetryEvent):
                telemetry[value.id] = value
            else:
                raise AssertionError(f"Unexpected stored model: {type(value).__name__}")

        async def refresh(self, value):
            pass

        async def commit(self):
            pass

        async def flush(self):
            pass

    class ClearAnswerJudge:
        def __init__(self, *args):
            self.used_tokens = 0
            self.calls = []

        async def json(self, config, task, payload):
            dimensions = {"logic", "communication"}
            topic_type = payload["topic"]["type"]
            if "岗位" in payload["current_question"]:
                dimensions.add("motivation")
            elif topic_type == "project_deep_dive" and (
                not project_background_only
                or any(word in payload["current_question"] for word in ("负责", "独立", "职责"))
            ):
                dimensions.add("experience")
            elif topic_type in ("knowledge", "scenario"):
                dimensions.add("knowledge")
            # A clear technical or collaboration answer is not evidence of job interest.
            return {
                "intent": "answer",
                "answer_quality": "good",
                "suggested_action": "next",
                "assessments": [
                    {
                        "point_id": point["id"],
                        "quote": payload["answer"],
                        "reason": "回答清楚说明了本次实际问题。",
                        "evidence_status": "sufficient",
                    }
                    for point in payload["points"]
                    if point["dimension"] in dimensions
                ],
            }

    async def deliver_question(iid):
        checkpoint = copy.deepcopy(interview.engine_checkpoint)
        generation = checkpoint["pending_generation"]
        async with MemorySession() as db:
            turn = await interviews.question(
                db,
                interview,
                checkpoint,
                generation["fallback"],
                generation["kind"],
                generation["topic"]["id"],
            )
        generated_questions.append(turn)
        if turn.kind == "follow_up":
            state = interview.engine_checkpoint["progress"]["topics"][turn.topic_id]
            state["asked_followups"] = state.get("asked_followups", []) + [turn.content]

    async def finish(db, value, reason, **kwargs):
        value.status = "completed"
        value.end_reason = reason

    async def no_external_work(*args, **kwargs):
        pass

    monkeypatch.setattr(interviews, "async_session", MemorySession)
    monkeypatch.setattr(interviews, "Gateway", ClearAnswerJudge)
    monkeypatch.setattr(interviews, "generate_pending", deliver_question)
    monkeypatch.setattr(interviews, "finish", finish)
    monkeypatch.setattr(interviews, "emit", no_external_work)
    monkeypatch.setattr(interviews, "emit_question", no_external_work)
    monkeypatch.setattr(interviews, "dispatch_jobs", no_external_work)
    interview.engine_checkpoint["current_turn_id"] = opening.id

    for index in range(30):
        checkpoint = interview.engine_checkpoint
        current = turns[checkpoint["current_turn_id"]]
        if "岗位" in current.content:
            content = "我喜欢通过接口设计解决具体问题，课程项目让我想继续做后端开发。"
        elif project_background_only and "主要解决什么问题" in current.content:
            content = "这个课程项目帮助同学检索课程资料。"
        elif any(word in current.content for word in ("负责", "独立", "职责")):
            content = "我独立完成检索接口，用同一组课程问题测试并比较两种实现。"
        else:
            content = "我先确认目标，再比较两种方法，通过同一组测试检查结果。"
        answer = InterviewTurn(
            id=f"answer-{index}",
            interview_id=interview.id,
            seq=max(turn.seq for turn in turns.values()) + 1,
            role="candidate",
            kind="answer",
            topic_id=current.topic_id,
            question_turn_id=current.id,
            content=content,
            interrupted=False,
        )
        turns[answer.id] = answer
        checkpoint.update(pending_action="judge", pending_answer_id=answer.id)
        await interviews.advance(interview.id)
        if interview.status != "in_progress" or interview.engine_checkpoint["phase"] == "candidate_qa":
            break

    check = completion_check(plan, interview.engine_checkpoint["progress"])
    assert interview.engine_checkpoint["phase"] == "candidate_qa", check["unresolved"]
    assert check["complete"]
    assert any("岗位" in turn.content for turn in generated_questions)
    if project_background_only:
        assert any(
            turn.topic_id == plan["topics"][0]["id"]
            and turn.kind == "follow_up"
            and any(word in turn.content for word in ("负责", "独立", "职责"))
            for turn in generated_questions
        )
    for topic in plan["topics"]:
        state = interview.engine_checkpoint["progress"]["topics"][topic["id"]]
        assert state["follow_up_count"] <= topic["max_follow_ups"]


@pytest.mark.parametrize("suggested", ["p1", "p2", "", "foreign-probe"])
def test_probe_routing_skips_directions_already_asked_or_answered(suggested):
    topic = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])["topics"][0]
    state = {"used_probe_ids": ["p1"], "addressed_probe_ids": ["p2"]}
    probe = interviews.follow_up_probe(topic, state, {"follow_up_probe_id": suggested})
    assert probe is not None
    assert probe["id"] == "p3"


def test_probe_routing_preserves_an_available_judge_direction():
    topic = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])["topics"][0]
    state = {"used_probe_ids": ["p1"], "addressed_probe_ids": ["p2"]}
    probe = interviews.follow_up_probe(topic, state, {"follow_up_probe_id": "p4"})
    assert probe is not None
    assert probe["id"] == "p4"


def test_exhausted_probe_directions_do_not_restart_the_chain():
    topic = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])["topics"][0]
    state = {"used_probe_ids": ["p1", "p3"], "addressed_probe_ids": ["p2", "p4", "p5"]}
    assert interviews.follow_up_probe(topic, state, {"follow_up_probe_id": "p1"}) is None
