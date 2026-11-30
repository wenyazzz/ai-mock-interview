"""Report failures keep actionable, safe diagnostics without changing normal user records."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.core.security import utcnow, uuid7
from app.integrations.llm.gateway import Gateway
from app.model_registry import Interview, InterviewTurn, Report
from app.modules.interviews.domain.rules import build_plan, mark_asked, new_progress
from app.modules.reports.service import generate_report


async def report_fixture(db, admin):
    plan = build_plan("general", 15, "standard", "后端开发工程师", ["MySQL"])
    progress = new_progress(plan)
    first = plan["topics"][0]
    mark_asked(progress, plan, first["id"])
    iid, question_id, answer_id = uuid7(), uuid7(), uuid7()
    db.add(
        Interview(
            id=iid,
            user_id=admin["id"],
            status="completed",
            started_at=utcnow(),
            ended_at=utcnow(),
            resource_version=5,
            recruitment_stage="campus",
            type="general",
            duration_min=15,
            end_reason="user_end",
            outline=plan,
            assessment_plan=plan["assessment_plan"],
            engine_checkpoint={"progress": progress, "elapsed_ms": 120000},
            model_routes_snapshot={
                "reporter": {
                    "id": "configured-provider",
                    "preset": "custom",
                    "base_url": "http://localhost:3425",
                    "model": "actual-json-model",
                    "api_key_enc": "",
                    "version": 1,
                    "supports_json": False,
                }
            },
            input_snapshot={"title": "后端开发工程师", "resume": None, "jd_text": ""},
            usage={"total_tokens": 100},
        )
    )
    await db.flush()
    db.add_all(
        [
            InterviewTurn(
                id=question_id,
                interview_id=iid,
                seq=1,
                role="interviewer",
                topic_id=first["id"],
                kind="question",
                content="请介绍个人贡献和方案选择。",
            ),
            InterviewTurn(
                id=answer_id,
                interview_id=iid,
                seq=2,
                role="candidate",
                topic_id=first["id"],
                question_turn_id=question_id,
                kind="answer",
                content="我负责实现接口，通过测试确认方案能够满足课程项目要求。",
            ),
            Report(id=uuid7(), interview_id=iid, status="generating", revision=1),
        ]
    )
    await db.commit()
    return iid


@pytest.mark.asyncio
async def test_permanent_provider_rejection_is_not_repeated_and_status_survives_failure(
    db, admin, monkeypatch
):
    iid = await report_fixture(db, admin)
    calls = []

    async def rejected(self, config, task, payload, **options):
        calls.append(task)
        self._record(task, config["model"], 250, 3500)
        raise AppError(
            502,
            "MODEL_API_ERROR",
            "模型服务暂时不可用，请检查配置后重试",
            {
                "provider_status": 400,
                "provider_code": "unsupported_parameter",
                "parameter": "max_tokens",
                "api_key": "{{SECRET_notoutputreport29}}",
                "candidate_text": "不要展示原文",
            },
        )

    monkeypatch.setattr(Gateway, "json", rejected)
    await generate_report(iid)
    db.expire_all()
    report = await db.scalar(select(Report).where(Report.interview_id == iid))
    interview = await db.get(Interview, iid)
    assert report.status == "failed"
    assert calls == ["reporter"]
    assert report.error["details"]["provider_status"] == 400
    assert report.error["stage"] == "topic_evaluation"
    assert report.error["details"]["parameter"] == "max_tokens"
    assert (
        "api_key" not in report.error["details"] and "candidate_text" not in report.error["details"]
    )
    assert "HTTP 400" in report.error["message"]
    assert len(interview.usage["report_calls"]) == 1
    assert interview.usage["report_tokens"] == 3750


@pytest.mark.asyncio
async def test_transient_provider_failure_retries_once_and_preserves_revision(
    db, admin, monkeypatch
):
    iid = await report_fixture(db, admin)
    calls = []

    async def unavailable(self, config, task, payload, **options):
        calls.append(task)
        self._record(task, config["model"], 300, 3500)
        raise AppError(502, "MODEL_API_ERROR", "模型服务不可用", {"provider_status": 503})

    monkeypatch.setattr(Gateway, "json", unavailable)
    await generate_report(iid)
    db.expire_all()
    report = await db.scalar(select(Report).where(Report.interview_id == iid))
    interview = await db.get(Interview, iid)
    assert report.status == "failed" and report.revision == 1
    assert calls == ["reporter", "reporter"]
    assert report.error["details"]["provider_status"] == 503
    assert len(interview.usage["report_calls"]) == 2
    assert interview.usage["report_tokens"] == 7600


@pytest.mark.asyncio
async def test_reporter_context_only_contains_current_topic_points(db, admin, monkeypatch):
    iid = await report_fixture(db, admin)
    observed = []

    async def insufficient(self, config, task, payload, **options):
        observed.append(payload)
        return {
            "assessments": [],
            "highlights": [],
            "issues": [],
            "key_points": [],
            "rewrite_example": "",
            "next_steps": [],
        }

    monkeypatch.setattr(Gateway, "json", insufficient)
    await generate_report(iid)
    assert len(observed) == 1
    payload = observed[0]
    assert {p["id"] for p in payload["points"]} == set(payload["topic"]["assessment_point_ids"])
    assert payload["output_constraints"]["max_assessments"] == len(payload["points"])
    assert payload["output_constraints"]["max_quote_chars"] == 300
    assert len(payload["answers"]) == 1


@pytest.mark.asyncio
async def test_reasoning_output_limit_does_not_retry_same_insufficient_budget(
    db, admin, monkeypatch
):
    iid = await report_fixture(db, admin)
    calls = []

    async def exhausted(self, config, task, payload, **options):
        calls.append(task)
        raise AppError(
            502,
            "MODEL_OUTPUT_LIMIT",
            "报告模型推理消耗了全部输出预算，请提高 REPORTER_MAX_TOKENS 后重试",
            {
                "provider_status": 502,
                "reason_code": "reasoning_budget_exhausted",
                "retryable": False,
            },
        )

    monkeypatch.setattr(Gateway, "json", exhausted)
    await generate_report(iid)
    db.expire_all()
    report = await db.scalar(select(Report).where(Report.interview_id == iid))
    assert calls == ["reporter"]
    assert report.status == "failed"
    assert report.error["code"] == "MODEL_OUTPUT_LIMIT"
    assert "REPORTER_MAX_TOKENS" in report.error["message"]
    assert report.error["details"]["reason_code"] == "reasoning_budget_exhausted"
