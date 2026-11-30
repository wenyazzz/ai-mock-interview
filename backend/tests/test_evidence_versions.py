"""Focused checks for immutable corrections, report reuse and candidate-only artifacts."""

from __future__ import annotations

import copy
import hashlib

import pytest
from sqlalchemy import select

from app.core.security import utcnow, uuid7
from app.model_registry import (
    AnswerAttempt,
    Interview,
    InterviewTurn,
    Report,
    ReportSnapshot,
    TaskSubmission,
)
from app.modules.interviews.domain.rules import (
    build_plan,
    mark_asked,
    new_progress,
    record_assessments,
)
from app.modules.interviews.service import effective_turns
from app.modules.reports.service import (
    focused_outcome,
    generate_report,
    validate_artifact_evidence,
    validate_evaluation,
)


async def saved_interview(db, admin):
    plan = build_plan("general", 15, "standard", "后端开发", ["SQL"])
    iid = uuid7()
    progress = new_progress(plan)
    interview = Interview(
        id=iid,
        user_id=admin["id"],
        status="completed",
        type="general",
        duration_min=15,
        started_at=utcnow(),
        ended_at=utcnow(),
        end_reason="user_end",
        outline=plan,
        assessment_plan=plan["assessment_plan"],
        input_snapshot={"evidence_version": "revisions_v1"},
        model_routes_snapshot={
            "judge": {"id": "mock", "preset": "mock", "model": "mock", "version": 1},
            "reporter": {"id": "mock", "preset": "mock", "model": "mock", "version": 1},
        },
        engine_checkpoint={},
    )
    db.add(interview)
    await db.flush()
    answers = []
    for index, topic in enumerate(plan["topics"][:2]):
        mark_asked(progress, plan, topic["id"])
        question = InterviewTurn(
            id=uuid7(),
            interview_id=iid,
            seq=index * 2 + 1,
            role="interviewer",
            topic_id=topic["id"],
            kind="question",
            content="请说明你的实现和验证。",
        )
        answer = InterviewTurn(
            id=uuid7(),
            interview_id=iid,
            seq=index * 2 + 2,
            role="candidate",
            topic_id=topic["id"],
            question_turn_id=question.id,
            kind="answer",
            content=f"我负责第 {index + 1} 个接口，通过单元测试验证边界。",
            asr_meta={"evidence_version": "revisions_v1"},
        )
        entry = {
            "point_id": topic["assessment_point_ids"][0],
            "evidence_status": "sufficient",
            "quote": answer.content,
            "reason": "有明确行动",
            "revision": 1,
        }
        answer.judge = {"intent": "answer", "evidence_revision": 1, "assessments": [entry]}
        db.add_all([question, answer])
        record_assessments(progress, plan, topic["id"], answer.id, answer.content, [entry])
        progress["topics"][topic["id"]].update(
            follow_up_count=2, started_elapsed_ms=30000, addressed_probe_ids=["p1"]
        )
        answers.append(answer)
    interview.engine_checkpoint = {"progress": progress, "elapsed_ms": 120000, "session_version": 1}
    report = Report(id=uuid7(), interview_id=iid, status="generating")
    db.add(report)
    await db.commit()
    return interview, answers, report


@pytest.mark.asyncio
async def test_revision_preserves_original_hash_and_budget_and_refuses_stale_edit(
    client, db, admin
):
    interview, answers, report = await saved_interview(db, admin)
    original = answers[0].content
    attempt = AnswerAttempt(
        id=uuid7(),
        interview_id=interview.id,
        question_turn_id=answers[0].question_turn_id,
        session_version=1,
        mode="text",
        status="accepted",
        candidate_turn_id=answers[0].id,
        content_hash=hashlib.sha256(original.encode()).hexdigest(),
    )
    db.add(attempt)
    await db.commit()
    url = f"/api/v1/interviews/{interview.id}/turns/{answers[0].id}/revisions"
    body = {"base_revision": 1, "content": "我负责 PostgreSQL 接口，通过单元测试验证边界。"}
    response = await client.post(url, json=body)
    assert response.status_code == 201, response.text
    assert response.json()["revision"] == 2
    assert (await client.post(url, json=body)).json()["revision"] == 2
    assert (await client.post(url, json={**body, "content": "另一段文字"})).status_code == 409
    await db.refresh(interview)
    await db.refresh(answers[0])
    await db.refresh(attempt)
    assert answers[0].content == original
    assert attempt.content_hash == hashlib.sha256(original.encode()).hexdigest()
    effective = (await effective_turns(db, answers))[0]
    assert effective.content == body["content"] and effective.revision == 2
    assert interview.status == "completed"
    state = interview.engine_checkpoint["progress"]["topics"][answers[0].topic_id]
    assert state["follow_up_count"] == 2 and state["started_elapsed_ms"] == 30000
    assert not state["assessable"] and state["addressed_probe_ids"] == []
    assert interview.engine_checkpoint["elapsed_ms"] == 120000


def test_revision_citation_cannot_reuse_old_text():
    answer = InterviewTurn(id="a", role="candidate", kind="answer", content="现在使用 PostgreSQL")
    answer.revision = 2
    answer.evidence_version_required = True
    entry = {
        "point_id": "p",
        "turn_id": "a",
        "revision": 1,
        "quote": "PostgreSQL",
        "score": 80,
        "reason": "技术选择",
        "evidence_status": "sufficient",
    }
    assert validate_evaluation(
        {"assessments": [entry]}, {"assessment_point_ids": ["p"]}, [answer]
    ) == ([], False)
    entry["revision"] = 2
    assert validate_evaluation({"assessments": [entry]}, {"assessment_point_ids": ["p"]}, [answer])[
        1
    ]


def test_preset_code_is_never_candidate_artifact_evidence():
    submission = TaskSubmission(
        id="artifact", revision=1, code="value = read()\nif value is None:\n    return 404"
    )
    source = "value = read()\nreturn value"
    entry = {
        "artifact_id": "artifact",
        "revision": 1,
        "locator": {"line_start": 1, "line_end": 1},
        "quote": "value = read()",
    }
    assert not validate_artifact_evidence({"artifact_evidence": [entry]}, [submission], source)
    entry.update(
        locator={"line_start": 2, "line_end": 3}, quote="if value is None:\n    return 404"
    )
    assert (
        len(validate_artifact_evidence({"artifact_evidence": [entry]}, [submission], source)) == 1
    )


def test_focused_success_requires_all_criteria_and_current_evidence():
    answer = InterviewTurn(
        id="a", role="candidate", kind="answer", content="先确认输入，再补边界测试"
    )
    answer.revision = 2
    entries = [
        {
            "criterion": "定位输入",
            "status": "met",
            "turn_id": "a",
            "revision": 2,
            "quote": "先确认输入",
        }
    ]
    assert (
        focused_outcome({"practice_assessments": entries}, [answer], ["定位输入", "验证边界"])[
            "outcome"
        ]
        == "insufficient_evidence"
    )
    entries.append(
        {
            "criterion": "验证边界",
            "status": "met",
            "turn_id": "a",
            "revision": 2,
            "quote": "补边界测试",
        }
    )
    assert (
        focused_outcome({"practice_assessments": entries}, [answer], ["定位输入", "验证边界"])[
            "outcome"
        ]
        == "achieved"
    )


@pytest.mark.asyncio
async def test_report_keeps_old_snapshot_and_only_reevaluates_changed_topic(
    client, db, admin, monkeypatch
):
    from app.integrations.llm.gateway import Gateway

    interview, answers, report = await saved_interview(db, admin)
    calls = []

    async def evaluate(self, config, task, payload, **kwargs):
        calls.append(payload["topic"]["id"])
        answer = payload["answers"][0]
        return {
            "assessments": [
                {
                    "point_id": payload["points"][0]["id"],
                    "turn_id": answer["id"],
                    "revision": answer["revision"],
                    "evidence_status": "sufficient",
                    "quote": answer["content"],
                    "reason": "存在具体行动",
                    "score": 70,
                }
            ],
            "highlights": ["说明了行动"],
            "issues": [],
            "key_points": [],
            "next_steps": [],
        }

    monkeypatch.setattr(Gateway, "json", evaluate)
    await generate_report(interview.id)
    first_calls = len(calls)
    assert first_calls == 2
    response = await client.post(
        f"/api/v1/interviews/{interview.id}/turns/{answers[0].id}/revisions",
        json={"base_revision": 1, "content": "更正为第二个接口，仍通过单元测试验证。"},
    )
    assert response.status_code == 201, response.text
    await generate_report(interview.id)
    assert len(calls) == first_calls + 1
    rows = (
        await db.scalars(
            select(ReportSnapshot)
            .where(ReportSnapshot.report_id == report.id)
            .order_by(ReportSnapshot.revision)
        )
    ).all()
    assert [row.revision for row in rows] == [1, 2]
    assert rows[0].evidence_versions[answers[0].id] == 1
    assert rows[1].evidence_versions[answers[0].id] == 2
    assert rows[0].payload["question_reviews"][0]["answers"][0]["content"] == answers[0].content


@pytest.mark.asyncio
async def test_revision_discards_unshown_generation_premise_without_resetting_budget(db, admin):
    from app.modules.interviews.service import invalidate_topic

    interview, answers, _ = await saved_interview(db, admin)
    cp = copy.deepcopy(interview.engine_checkpoint)
    topic = copy.deepcopy(interview.outline["topics"][0])
    topic["candidate_refs"] = [{"source_id": f"answer:{answers[0].id}", "quote": "旧判断"}]
    cp.update(
        pending_action="interviewer",
        pending_generation={
            "kind": "follow_up",
            "topic": topic,
            "probe_id": "p1",
            "follow_up_focus": "已完成上线的错误前提",
            "fallback": "上线后提升了多少？",
            "question_basis": {"candidate_refs": topic["candidate_refs"]},
            "grounding_sources": [{"text": "旧判断"}],
        },
    )
    interview.engine_checkpoint = cp
    await invalidate_topic(db, interview, topic["id"])
    pending = interview.engine_checkpoint["pending_generation"]
    assert "question_basis" not in pending and "grounding_sources" not in pending
    assert "probe_id" not in pending and pending["topic"]["candidate_refs"] == []
    assert "上线" not in pending["fallback"] and "上线" not in pending["follow_up_focus"]
    assert interview.engine_checkpoint["progress"]["topics"][topic["id"]]["follow_up_count"] == 2
