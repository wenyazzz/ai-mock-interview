from __future__ import annotations

import copy
import hashlib
import json
import re
import statistics
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session
from app.core.errors import AppError
from app.core.principals import Actor as User
from app.core.security import aware, uuid7
from app.integrations.llm.gateway import Gateway
from app.integrations.llm.prompt_versions import PROMPT_VERSIONS
from app.modules.interviews import service as interviews
from app.modules.interviews.service import (
    LABELS,
    REWRITE_VERSION,
    Evaluation,
    Interview,
    aggregate_dimensions,
    comparable_depth_profile,
    completion_check,
    config_snapshot,
    dispatch_jobs,
    effective_turns,
    grade_score,
    grounded_rewrite,
    knowledge_context,
    new_progress,
    owned,
    public_turn,
    record_assessments,
    report_scope,
    session_metrics,
    topic_dimensions,
)
from app.modules.interviews.service import session_locks as _locks
from app.modules.model_config.service import get_config
from app.modules.reports.models import Feedback, Report, ReportSnapshot

from . import repository
from .evaluation import (
    faithful_rewrite as faithful_rewrite,
)
from .evaluation import (
    focused_outcome as focused_outcome,
)
from .evaluation import (
    public_artifact as public_artifact,
)
from .evaluation import (
    speech_metrics as speech_metrics,
)
from .evaluation import (
    string_items as string_items,
)
from .evaluation import (
    validate_artifact_evidence as validate_artifact_evidence,
)
from .evaluation import (
    validate_evaluation as validate_evaluation,
)
from .schemas import FeedbackInput, RetryInput


def safe_failure_details(exc: Exception) -> dict[str, Any]:
    if not isinstance(exc, AppError) or not isinstance(exc.details, dict):
        return {}
    result: dict[str, Any] = {}
    status = exc.details.get("provider_status")
    if isinstance(status, int) and (not isinstance(status, bool)) and (100 <= status <= 599):
        result["provider_status"] = status
    for key in ("provider_code", "parameter", "retryable", "reason_code"):
        value = exc.details.get(key)
        if key == "retryable" and isinstance(value, bool):
            result[key] = value
        elif isinstance(value, str) and re.fullmatch("[A-Za-z0-9_.:-]{1,80}", value):
            result[key] = value
    return result


def transient_report_failure(exc: Exception) -> bool:
    if not isinstance(exc, AppError):
        return False
    if exc.code == "MODEL_TIMEOUT":
        return True
    if exc.code != "MODEL_API_ERROR":
        return False
    details = safe_failure_details(exc)
    if details.get("retryable") is False:
        return False
    status = details.get("provider_status")
    return status is None or status in (408, 425, 429) or status >= 500


def failure_message(exc: Exception) -> str:
    if not isinstance(exc, AppError):
        return "模型返回的报告格式不符合要求，请更换模型后重试"
    if exc.code in ("MODEL_OUTPUT_LIMIT", "TOKEN_LIMIT", "MODEL_CONTEXT_LIMIT"):
        return exc.message
    details = safe_failure_details(exc)
    status = details.get("provider_status")
    if status is None:
        return exc.message
    if status in (400, 422) and details.get("parameter"):
        return f"报告模型返回 HTTP {status}，不接受参数 {details['parameter']}。请检查所选模型的兼容接口配置后重试。"
    action = {
        400: "所选服务拒绝了报告请求，请检查模型和接口参数后重试",
        401: "所选报告服务密钥无效，请更新密钥后重新测试连接",
        403: "所选报告模型没有访问权限，请检查服务账号权限",
        404: "所选报告模型或接口不存在，请检查模型名和服务地址",
        422: "所选服务不接受当前报告请求参数，请检查聊天接口兼容性",
        429: "所选报告服务已限流，请稍后重试",
    }.get(status, "所选报告服务暂时不可用，请稍后重试或换用模型")
    return f"报告模型返回 HTTP {status}。{action}。"


def public_report(report: Report, interview: Interview) -> dict[str, Any]:
    response = {
        k: getattr(report, k)
        for k in (
            "id",
            "status",
            "report_scope",
            "overall_score",
            "grade",
            "summary",
            "progress",
            "coverage",
            "dimensions",
            "strengths",
            "improvements",
            "question_reviews",
            "speech_metrics",
            "next_steps",
            "rubric_version",
            "evaluator_version",
            "revision",
            "created_at",
        )
    }
    if response.get("created_at"):
        response["created_at"] = aware(response["created_at"]).isoformat()
    response.update(
        interview_id=interview.id,
        end_reason=interview.end_reason,
        assessment_plan_version=(interview.assessment_plan or {}).get("version", "plan_v1"),
        error_message=report.error.get("message") if report.error else None,
        request_id=report.error.get("request_id") if report.error else None,
        session_kind=interview.input_snapshot.get("session_kind", "interview"),
        practice_outcome=(report.coverage or {}).get("practice_outcome"),
        practice_target=interview.input_snapshot.get("practice_target"),
        evidence_versions=(report.coverage or {}).get("evidence_versions", {}),
        snapshot_revision=(report.coverage or {}).get("snapshot_revision"),
        latency_metrics=(report.coverage or {}).get("latency_metrics"),
    )
    return response


async def get_report(iid: str, db: AsyncSession, user: User):
    interview = await owned(db, iid, user.id)
    report = await repository.by_interview(db, iid)
    if not report:
        if interview.started_at and interview.status in ("completed", "abandoned"):
            from app.modules.jobs.service import enqueue

            report = Report(id=uuid7(), interview_id=iid, status="generating")
            repository.add_report(db, report)
            await db.flush()
            await enqueue(db, "report", iid, resource_version=report.revision)
            await db.commit()
            await dispatch_jobs()
        else:
            raise AppError(404, "NOT_FOUND", "这场面试还没有报告")
    response = public_report(report, interview)
    response["latency_metrics"] = await session_metrics(db, iid)
    return response


async def retry_report(iid: str, body: RetryInput, db: AsyncSession, user: User):
    from app.modules.jobs.service import enqueue

    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        report = await repository.by_interview(db, iid)
        if not report or report.status != "failed":
            raise AppError(409, "INVALID_STATE", "只有生成失败的报告可以重新生成")
        if body.model_config_id:
            config = await get_config(db, body.model_config_id)
            if not config or not config.last_test or (not config.last_test.get("ok")):
                raise AppError(409, "MODEL_NOT_CONFIGURED", "请选择测试通过的报告模型")
            routes = copy.deepcopy(interview.model_routes_snapshot)
            routes["reporter"] = config_snapshot(config)
            interviews.set_model_routes(interview, routes)
        report.revision += 1
        report.status = "generating"
        report.error = None
        report.progress = {"done": 0, "total": 1}
        await enqueue(db, "report", iid, resource_version=report.revision)
        await db.commit()
    await dispatch_jobs()
    return public_report(report, interview)


async def save_report_snapshot(db: AsyncSession, report: Report, interview: Interview) -> None:
    if report.status != "ready":
        return
    existing = await repository.snapshot_exists(db, report.id, report.revision)
    if existing:
        return
    versions = (report.coverage or {}).get("evidence_versions") or {
        answer["id"]: answer.get("revision", 1)
        for review in report.question_reviews
        for answer in review.get("answers", [])
    }
    config = interview.model_routes_snapshot.get("reporter", {})
    repository.add_snapshot(
        db,
        ReportSnapshot(
            id=uuid7(),
            report_id=report.id,
            revision=report.revision,
            payload=json_ready(public_report(report, interview)),
            evidence_versions=versions,
            config_snapshot={
                "model": {key: config.get(key) for key in ("id", "model", "version")},
                "rubric_version": report.rubric_version,
                "assessment_plan_version": interview.assessment_plan.get("version"),
                "knowledge_version": interview.input_snapshot.get("capability_snapshot", {}).get(
                    "content_version"
                ),
                "strategy_version": interview.input_snapshot.get("strategy_version"),
                "prompt_versions": interview.prompt_versions,
            },
        ),
    )


async def reevaluate_report(iid: str, body: RetryInput, db: AsyncSession, user: User):
    from app.modules.jobs.service import enqueue

    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        report = await repository.by_interview(db, iid)
        if (
            not report
            or interview.status not in ("completed", "abandoned")
            or report.status == "generating"
        ):
            raise AppError(409, "INVALID_STATE", "请等待当前报告生成完毕后再重新评估")
        await save_report_snapshot(db, report, interview)
        if body.model_config_id:
            config = await get_config(db, body.model_config_id)
            if not config or not config.last_test or (not config.last_test.get("ok")):
                raise AppError(409, "MODEL_NOT_CONFIGURED", "请选择测试通过的报告模型")
            interviews.set_model_routes(
                interview, {**interview.model_routes_snapshot, "reporter": config_snapshot(config)}
            )
        report.revision += 1
        report.status = "generating"
        report.error = None
        report.progress = {"done": 0, "total": 1}
        await enqueue(db, "report", iid, resource_version=report.revision)
        await db.commit()
    await dispatch_jobs()
    return public_report(report, interview)


async def generate_report(
    iid: str,
    expected_revision: int | None = None,
    _gateway: Gateway | None = None,
    _overall_attempt: int = 0,
) -> None:
    async with async_session() as db:
        interview = await interviews.get_record(db, iid)
        report = await repository.by_interview(db, iid)
        if (
            not interview
            or interview.deleted_at
            or interview.status not in ("completed", "abandoned")
            or (not report)
            or (report.status != "generating")
        ):
            return
        revision = report.revision
        if expected_revision is not None and revision != expected_revision:
            return
        resource_version = interview.resource_version
        prompt_versions = {
            **(interview.prompt_versions or {}),
            "reporter": PROMPT_VERSIONS["reporter"],
        }
        if prompt_versions != interview.prompt_versions:
            if not await repository.lock_generation(db, report.id, revision):
                await db.rollback()
                return
            updated = await interviews.update_report_prompt_version(
                db, iid, resource_version, prompt_versions
            )
            if not updated:
                await db.rollback()
                return
            await interviews.refresh_record(db, interview)
            await db.commit()
        plan = copy.deepcopy(interview.outline)
        turns = await interviews.turns_for_report(db, iid)
        turns = await effective_turns(db, turns)
        if interview.input_snapshot.get("evidence_version") == "revisions_v1":
            for turn in turns:
                turn.evidence_version_required = turn.role == "candidate"
        versions = {
            turn.id: getattr(turn, "revision", 1) for turn in turns if turn.role == "candidate"
        }
        submissions = await interviews.submissions_for_report(db, iid)
        previous_snapshot = await repository.latest_snapshot(db, report.id)
        cached_reviews = (
            {
                review["topic_id"]: review
                for review in previous_snapshot.payload.get("question_reviews", [])
            }
            if previous_snapshot
            else {}
        )
        focused = interview.input_snapshot.get("session_kind") == "focused_practice"
        practice_target = interview.input_snapshot.get("practice_target") or {}
        practice_result = focused_outcome({}, [], practice_target.get("success_criteria", []))
        cp = interview.engine_checkpoint or {}
        runtime = cp.get("progress", new_progress(plan))
        progress = new_progress(plan)
        progress["topics"] = {
            tid: {**state, "assessable": False, "depth_satisfied": False}
            for tid, state in runtime["topics"].items()
        }
        progress["points"] = {
            pid: {
                **state,
                "status": "pending" if state["status"] != "not_asked" else "not_asked",
                "evidence": [],
            }
            for pid, state in runtime["points"].items()
        }
        topics = [
            t
            for t in plan["topics"]
            if any(
                a.role == "candidate" and a.kind != "meta" and (a.topic_id == t["id"])
                for a in turns
            )
        ]
        await repository.set_progress(db, report.id, revision, 0, max(1, len(topics)))
        await db.commit()
        gateway = _gateway or Gateway()
        reviews: list[dict[str, Any]] = []
        next_steps: list[dict[str, Any]] = []
        strengths: list[dict[str, Any]] = []
        improvements: list[dict[str, Any]] = []
        failure_stage = "topic_evaluation"
        try:
            for index, topic in enumerate(topics):
                answers = [
                    t
                    for t in turns
                    if t.role == "candidate" and t.kind == "answer" and (t.topic_id == topic["id"])
                ]
                questions = [
                    t
                    for t in turns
                    if t.role == "interviewer" and t.topic_id == topic["id"] and (not t.interrupted)
                ]
                outcome_map = {a.id: (a.judge or {}).get("intent") for a in answers}
                relevant_answers = [
                    a for a in answers if outcome_map.get(a.id) not in ("skip", "replay", "meta")
                ]
                topic_artifacts = [
                    submission for submission in submissions if submission.topic_id == topic["id"]
                ]
                fingerprint = hashlib.sha256(
                    json.dumps(
                        {
                            "answers": [
                                (answer.id, getattr(answer, "revision", 1), answer.content)
                                for answer in relevant_answers
                            ],
                            "questions": [
                                (question.id, question.content) for question in questions
                            ],
                            "topic": topic,
                            "rubric": interview.assessment_plan.get("rubric_version"),
                            "model": {
                                key: interview.model_routes_snapshot["reporter"].get(key)
                                for key in ("id", "model", "version")
                            },
                            "prompt": interview.prompt_versions.get("reporter"),
                            "rewrite_version": REWRITE_VERSION,
                            "knowledge_version": plan.get("capability_snapshot", {}).get(
                                "content_version"
                            ),
                            "knowledge_card_versions": [
                                {"id": card["id"], "version": card["version"]}
                                for card in plan.get("capability_snapshot", {}).get(
                                    "knowledge_cards", []
                                )
                                if card["id"] in topic.get("knowledge_card_ids", [])
                            ],
                            "depth_calibration": {
                                key: plan.get("capability_snapshot", {})
                                .get("calibration", {})
                                .get(key)
                                for key in (
                                    "calibration_version",
                                    "record_sha256",
                                    "judge_prompt_version",
                                )
                            },
                            "artifacts": [
                                (submission.id, submission.revision)
                                for submission in topic_artifacts
                            ],
                        },
                        sort_keys=True,
                        ensure_ascii=False,
                    ).encode()
                ).hexdigest()
                cached = cached_reviews.get(topic["id"], {})
                result: dict[str, Any] = {
                    "assessments": [],
                    "highlights": [],
                    "issues": [],
                    "key_points": [],
                    "rewrite_example": "",
                    "next_steps": [],
                }
                valid: list[dict[str, Any]] = []
                if cached.get("evidence_fingerprint") == fingerprint and isinstance(
                    cached.get("evaluation"), dict
                ):
                    result = cached["evaluation"]
                    valid, _ = validate_evaluation(result, topic, relevant_answers)
                elif relevant_answers:
                    payload = {
                        "topic": topic,
                        "questions": [{"id": t.id, "content": t.content} for t in questions],
                        "question_bases": {
                            t.id: interview.engine_checkpoint.get("question_bases", {})[t.id]
                            for t in questions
                            if t.id in interview.engine_checkpoint.get("question_bases", {})
                        },
                        "answers": [
                            {
                                "id": a.id,
                                "revision": getattr(a, "revision", 1),
                                "content": a.content,
                                "source": a.source,
                            }
                            for a in relevant_answers
                        ],
                        "artifacts": [
                            public_artifact(submission, topic.get("task", {}).get("code", ""))
                            for submission in topic_artifacts
                        ],
                        "knowledge_snapshot": [
                            card
                            for card in interview.input_snapshot.get("capability_snapshot", {}).get(
                                "knowledge_cards", []
                            )
                            if card.get("id") in topic.get("knowledge_card_ids", [])
                        ][:4],
                        "capability_plan": [
                            capability
                            for capability in interview.input_snapshot.get(
                                "capability_snapshot", {}
                            ).get("capabilities", [])
                            if capability.get("id") in topic.get("capability_ids", [])
                        ],
                        "practice_target": practice_target if focused else None,
                        "study_material": knowledge_context(
                            interview.input_snapshot.get("knowledge_snapshot", {}), topic
                        ),
                        "points": [
                            p
                            for p in plan["assessment_plan"]["points"]
                            if p["id"] in topic["assessment_point_ids"]
                        ],
                        "output_constraints": {
                            "max_assessments": len(topic["assessment_point_ids"]),
                            "max_quote_chars": 300,
                            "max_comment_chars": 200,
                            "max_practice_steps": 3,
                            "instruction": "每个考察点合并整条问答链评价一次，引用必须含 turn_id、revision、quote。短而完整的回答不因字数少扣分，合理替代方案可以得分，技术正确性与表达分别判断。rewrite_segments 返回 2–4 句自然整理 text，每句 source_refs 指向 turn_id、revision、quote 完整原文句子；允许重排、去口头词、去重复、将‘这块是我来负责的’改为‘我负责’，保留所有限定、否定、计划状态，不新增实体、数字、职责或结果。artifact_evidence 引用候选人代码的 artifact_id、revision、locator.line_start/line_end、quote；预置材料不是候选人能力证据，verification_plan 仅是提出的计划，未运行代码不能声称验证通过。有 practice_target 时返回 practice_assessments，逐项包含 criterion 原文、status=met/not_met/unknown 及 turn_id、revision、quote。",
                        },
                        "resume": interview.input_snapshot.get("resume"),
                        "jd_text": interview.input_snapshot.get("jd_text"),
                        "recruitment_stage": interview.recruitment_stage,
                        "difficulty": interview.difficulty,
                        "rubric_version": "rubric_v2",
                    }
                    for repair in range(2):
                        try:
                            result = await gateway.json(
                                interview.model_routes_snapshot["reporter"],
                                "reporter",
                                payload,
                                max_attempts=1,
                            )
                            result = Evaluation.model_validate(result).model_dump()
                            valid, clean = validate_evaluation(result, topic, relevant_answers)
                            if clean or repair:
                                break
                            payload["repair_instruction"] = (
                                "引用只能来自当前 answers 指定 turn 和 revision 的原文，并返回合法 point_id、score。不能引用旧版本或其他话题。"
                            )
                        except (AppError, ValueError, TypeError) as exc:
                            if isinstance(exc, AppError) and exc.code in (
                                "MODEL_TIMEOUT",
                                "MODEL_API_ERROR",
                                "MODEL_OUTPUT_LIMIT",
                                "TOKEN_LIMIT",
                                "MODEL_CONTEXT_LIMIT",
                            ):
                                raise
                            if repair:
                                raise
                            payload["repair_instruction"] = (
                                "上次返回格式无效，请只按指定的 JSON 结构返回，引用必须来自指定候选人作答。"
                            )
                valid_scores: list[float] = []
                for answer in answers:
                    entries = [entry for entry in valid if entry["turn_id"] == answer.id]
                    question_turn = next(
                        (q for q in questions if q.id == answer.question_turn_id), None
                    )
                    recorded = record_assessments(
                        progress,
                        plan,
                        topic["id"],
                        answer.id,
                        answer.content,
                        entries,
                        is_follow_up=question_turn is not None
                        and question_turn.kind == "follow_up",
                        outcome="skipped" if outcome_map.get(answer.id) == "skip" else "answered",
                    )
                    valid_scores.extend(e["score"] for e in recorded if "score" in e)
                highlights, issues, key_points = (
                    string_items(result, name) for name in ("highlights", "issues", "key_points")
                )
                rewrite = grounded_rewrite(result, relevant_answers) if valid else {}
                if focused:
                    practice_result = focused_outcome(
                        result, relevant_answers, practice_target.get("success_criteria", [])
                    )
                review = {
                    "topic_id": topic["id"],
                    "title": questions[0].content if questions else topic["seed_question"],
                    "question": questions[0].content if questions else topic["seed_question"],
                    "questions": [json_ready(public_turn(q)) for q in questions],
                    "answers": [json_ready(public_turn(a)) for a in answers],
                    "assessment_status": "assessed" if valid else "insufficient_evidence",
                    "score": round(statistics.mean(valid_scores), 1) if valid_scores else None,
                    "highlights": highlights if valid else [],
                    "issues": issues if valid else [],
                    "key_points": key_points,
                    "rewrite_example": rewrite.get("text", ""),
                    "rewrite_segments": rewrite.get("segments", []),
                    "rewrite_status": rewrite.get("status"),
                    "rewrite_note": rewrite.get("note", ""),
                    "question_depths": {
                        question.id: cp.get("question_depths", {})[question.id]
                        for question in questions
                        if question.id in cp.get("question_depths", {})
                    },
                    "artifacts": [
                        public_artifact(submission, topic.get("task", {}).get("code", ""))
                        for submission in topic_artifacts
                    ],
                    "artifact_evidence": validate_artifact_evidence(
                        result, topic_artifacts, topic.get("task", {}).get("code", "")
                    ),
                    "evaluation_notes": ["现场代码未执行；验证计划表示候选人提出的办法。"]
                    if topic_artifacts
                    else [],
                    "evidence_fingerprint": fingerprint,
                    "evaluation": result,
                }
                reviews.append(review)
                evidence_ids = {e["turn_id"] for e in valid}
                if valid and highlights:
                    strengths.append(
                        {
                            "topic_id": topic["id"],
                            "text": highlights[0],
                            "evidence_turn_ids": list(evidence_ids),
                            "quote": valid[0]["quote"],
                        }
                    )
                if valid and issues:
                    improvements.append(
                        {
                            "topic_id": topic["id"],
                            "text": issues[0],
                            "evidence_turn_ids": list(evidence_ids),
                            "quote": valid[0]["quote"],
                        }
                    )
                steps = result.get("next_steps", [])
                if isinstance(steps, list):
                    for step in steps:
                        if (
                            not isinstance(step, dict)
                            or not isinstance(step.get("topic_ids"), list)
                            or set(step["topic_ids"]) != {topic["id"]}
                            or (
                                not set(step.get("target_dimensions", []))
                                <= set(topic_dimensions(plan, topic))
                            )
                            or (not isinstance(step.get("evidence_turn_ids"), list))
                            or (not step["evidence_turn_ids"])
                            or (not set(step["evidence_turn_ids"]) <= evidence_ids)
                            or (
                                not all(
                                    isinstance(step.get(k), str) and step[k].strip()
                                    for k in ("gap", "exercise")
                                )
                            )
                            or (not isinstance(step.get("success_criteria"), list))
                            or (not step["success_criteria"])
                            or (not all(isinstance(s, str) for s in step["success_criteria"]))
                        ):
                            continue
                        next_steps.append(
                            {
                                **step,
                                "kind": "improvement",
                                "success_criteria": step["success_criteria"][:5],
                            }
                        )
                async with _locks[iid]:
                    await interviews.refresh_record(db, interview)
                    await repository.refresh_report(db, report)
                    if (
                        interview.deleted_at
                        or interview.resource_version != resource_version
                        or report.revision != revision
                        or (report.status != "generating")
                    ):
                        return
                    await repository.set_progress(
                        db, report.id, revision, index + 1, max(1, len(topics))
                    )
                    await db.commit()
            failure_stage = "aggregation"
            dimensions = aggregate_dimensions(plan, progress)
            check = completion_check(plan, progress)
            scope = report_scope(check, [d["assessment_status"] == "assessed" for d in dimensions])
            overall, grade = grade_score(dimensions, scope)
            check["evidence_versions"] = versions
            check["snapshot_revision"] = revision
            check["latency_metrics"] = await session_metrics(db, iid)
            labels = [
                LABELS.get(g["dimension"], g["dimension"])
                for g in check["unresolved"]
                if g["dimension"] in LABELS
            ]
            gaps = list(dict.fromkeys(labels))
            if scope == "full":
                summary = "本场已获得全部核心考察点的证据，并完成必要的独立话题和深挖。请结合逐题反馈安排下一次练习。"
            elif scope == "partial":
                summary = "本场已取得部分可判断的作答证据。" + (
                    "尚需补充" + "、".join(gaps) + "的考察，暂不提供总分。"
                    if gaps
                    else "独立话题或深挖还未完成，暂不提供总分。"
                )
            else:
                summary = "本场尚未取得可支持能力评价的具体作答证据。已保存提交记录，可以先准备一段真实经历和目标岗位要求后再练习。"
            if focused:
                overall, grade = (None, None)
                scope = (
                    "partial"
                    if any(review["assessment_status"] == "assessed" for review in reviews)
                    else "brief"
                )
                check.update(
                    practice_outcome=practice_result["outcome"],
                    practice_assessments=practice_result["assessments"],
                    complete=interview.end_reason == "practice_completed",
                    unresolved=[],
                )
                summary = {
                    "achieved": "专项反馈：本次回答达到了已设定的练习目标。可以换一个场景检查迁移。",
                    "needs_practice": "专项反馈：本次已有可判断的证据，部分完成标准仍需练习。请结合原话和下一步动作继续。",
                    "insufficient_evidence": "专项反馈：本次证据尚不足以确认练习目标，已保留你的回答。下一次围绕完成标准提供具体判断和验证办法。",
                }[practice_result["outcome"]]
                dimensions = [
                    dimension
                    for dimension in dimensions
                    if dimension["assessment_status"] == "assessed"
                ]
                if not next_steps and practice_target.get("success_criteria"):
                    next_steps.append(
                        {
                            "kind": "coverage_gap",
                            "topic_ids": [topic["id"] for topic in plan["topics"]],
                            "target_dimensions": plan["assessment_plan"]["required_dimensions"],
                            "evidence_turn_ids": [],
                            "gap": practice_target.get("gap", "继续检查本次练习目标"),
                            "exercise": practice_target.get(
                                "exercise", "换一个具体场景，说明判断依据并提出验证办法。"
                            ),
                            "success_criteria": practice_target["success_criteria"],
                        }
                    )
            if (
                settings.mock_llm
                and interview.model_routes_snapshot["reporter"].get("preset") == "mock"
            ):
                summary = "开发测试模型生成，仅用于验证流程。" + summary
            missing = [d for d in dimensions if d["assessment_status"] != "assessed"]
            if not focused:
                for dimension in missing:
                    if len(next_steps) >= 3:
                        break
                    topic_ids = [
                        topic["id"]
                        for topic in plan["topics"]
                        if dimension["key"] in topic_dimensions(plan, topic)
                    ]
                    if not topic_ids:
                        continue
                    next_steps.append(
                        {
                            "kind": "coverage_gap",
                            "topic_ids": topic_ids[:5],
                            "target_dimensions": [dimension["key"]],
                            "evidence_turn_ids": [],
                            "gap": "本场未充分考察" + dimension["label"],
                            "exercise": "围绕"
                            + dimension["label"]
                            + "提供具体回答，说明判断依据和验证方式。",
                            "success_criteria": [
                                "覆盖" + dimension["label"] + "尚缺的证据",
                                "说明个人行动、判断依据和验证方式",
                            ],
                        }
                    )
            async with _locks[iid]:
                await interviews.refresh_record(db, interview)
                await repository.refresh_report(db, report)
                if (
                    interview.deleted_at
                    or interview.resource_version != resource_version
                    or report.revision != revision
                    or (report.status != "generating")
                ):
                    return
                config = interview.model_routes_snapshot["reporter"]
                values = {
                    "status": "ready",
                    "report_scope": scope,
                    "overall_score": overall,
                    "grade": grade,
                    "summary": summary,
                    "coverage": check,
                    "dimensions": dimensions,
                    "question_reviews": reviews,
                    "strengths": strengths[:3],
                    "improvements": improvements[:3],
                    "next_steps": next_steps[:3],
                    "speech_metrics": speech_metrics(turns),
                    "progress": {"done": max(1, len(topics)), "total": max(1, len(topics))},
                    "evaluator_version": f"{config['id']}:v{config['version']}/reporter:{interview.prompt_versions.get('reporter', 'v2')}",
                    "error": None,
                }
                written = await repository.save_completed(
                    db, report.id, revision, iid, resource_version, values
                )
                if written.rowcount == 1:
                    await repository.refresh_report(db, report)
                    await save_report_snapshot(db, report, interview)
                    await interviews.save_report_usage(
                        db,
                        iid,
                        resource_version,
                        {
                            **(interview.usage or {}),
                            "report_calls": gateway.calls,
                            "report_tokens": gateway.used_tokens,
                        },
                    )
                await db.commit()
        except (AppError, ValueError, TypeError, KeyError) as exc:
            if transient_report_failure(exc) and _overall_attempt == 0:
                await db.rollback()
                await generate_report(iid, revision, gateway, 1)
                return
            async with _locks[iid]:
                await db.rollback()
                error = {
                    "code": exc.code if isinstance(exc, AppError) else "MODEL_OUTPUT_INVALID",
                    "message": failure_message(exc),
                    "details": safe_failure_details(exc),
                    "stage": failure_stage,
                    "attempts": _overall_attempt + 1,
                    "request_id": uuid7(),
                }
                failure_written = await repository.save_failed(
                    db, iid, revision, resource_version, error
                )
                if failure_written.rowcount == 1:
                    await interviews.save_report_usage(
                        db,
                        iid,
                        resource_version,
                        {
                            **(interview.usage or {}),
                            "report_calls": gateway.calls,
                            "report_tokens": gateway.used_tokens,
                        },
                    )
                await db.commit()


def json_ready(data: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(data, default=_json_value))


async def feedback(body: FeedbackInput, db: AsyncSession, user: User):
    if body.target_type == "report":
        target = await repository.by_id(db, body.target_id)
        if not target:
            raise AppError(404, "NOT_FOUND", "没有找到这份报告")
        await owned(db, target.interview_id, user.id)
    else:
        target_turn = await interviews.get_turn(db, body.target_id)
        if not target_turn:
            raise AppError(404, "NOT_FOUND", "没有找到这道问题")
        await owned(db, target_turn.interview_id, user.id)
    item = Feedback(id=uuid7(), user_id=user.id, **body.model_dump())
    repository.add_feedback(db, item)
    await db.commit()
    return {"id": item.id}


async def trend(db: AsyncSession, user: User):
    records = await interviews.history_for_report(db, user.id)
    groups: dict[str, dict[str, Any]] = {}
    completed = 0
    minutes = 0.0
    for interview in records:
        if interview.status in ("completed", "abandoned"):
            completed += 1
        minutes += int((interview.engine_checkpoint or {}).get("elapsed_ms", 0)) / 60000
        report = await repository.by_interview(db, interview.id)
        if (
            not report
            or interview.input_snapshot.get("session_kind") == "focused_practice"
            or report.status != "ready"
            or (report.report_scope != "full")
            or (report.overall_score is None)
        ):
            continue
        snapshot = interview.input_snapshot
        conditions = {
            "stage": interview.recruitment_stage,
            "position_id": snapshot.get("position_id"),
            "jd": snapshot.get("jd_text"),
            "position": snapshot.get("position"),
            "job_parsed": snapshot.get("job_parsed"),
            "type": interview.type,
            "difficulty": interview.difficulty,
            "plan_version": interview.assessment_plan.get("version"),
            "rubric_version": report.rubric_version,
            "prompt_version": interview.prompt_versions.get("reporter"),
            "evaluator": report.evaluator_version,
            "capability_plan": snapshot.get("capability_snapshot", {}).get("capabilities"),
            "knowledge_version": snapshot.get("capability_snapshot", {}).get("content_version"),
            "study_material": snapshot.get("knowledge_snapshot", {}),
            "depth_calibration": {
                key: snapshot.get("capability_snapshot", {}).get("calibration", {}).get(key)
                for key in ("calibration_version", "record_sha256", "judge_prompt_version")
            },
            "strategy_version": snapshot.get("strategy_version"),
            "assistance": (interview.engine_checkpoint or {}).get("assistance", []),
            "capability_depth_profile": comparable_depth_profile(interview.engine_checkpoint or {})
            or {"unknown": ["unknown"]},
        }
        key = hashlib.sha256(
            json.dumps(conditions, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:24]
        label = f"{('校招' if interview.recruitment_stage == 'campus' else '实习')} · {snapshot.get('title', '目标岗位')} · {dict(general='综合面', professional='专业面', hr='HR 面')[interview.type]}"
        group = groups.setdefault(key, {"key": key, "label": label, "records": []})
        group["records"].append(
            {
                "interview_id": interview.id,
                "date": aware(interview.ended_at or interview.created_at).isoformat(),
                "score": report.overall_score,
                "dimensions": report.dimensions,
            }
        )
    output = list(groups.values())
    for group in output:
        group["records"].reverse()
    recent_dimensions = []
    if output:
        records = output[0]["records"][-3:]
        for dimension in records[-1]["dimensions"]:
            values = [
                d["score"]
                for r in records
                for d in r["dimensions"]
                if d["key"] == dimension["key"] and d["score"] is not None
            ]
            if values:
                recent_dimensions.append(
                    {
                        "key": dimension["key"],
                        "label": dimension.get("label", LABELS[dimension["key"]]),
                        "score": round(statistics.mean(values), 1),
                        "assessment_status": "assessed",
                        "group_label": output[0]["label"],
                        "record_count": len(records),
                    }
                )
    return {
        "groups": output,
        "recent_dimensions": recent_dimensions,
        "interview_count": len(records),
        "completed_count": completed,
        "practiced_minutes": round(minutes),
    }


async def report_snapshots(
    iid: str, db: AsyncSession, user: User, limit: int = 20, before: int | None = None
):
    await owned(db, iid, user.id)
    report = await repository.by_interview(db, iid)
    if not report:
        raise AppError(404, "NOT_FOUND", "没有找到这份报告")
    rows = await repository.snapshots_page(db, report.id, before, limit)
    return {
        "items": [
            {
                "revision": row.revision,
                "created_at": aware(row.created_at).isoformat(),
                "evidence_versions": row.evidence_versions,
                "report": row.payload,
            }
            for row in rows[:limit]
        ],
        "next_cursor": rows[limit - 1].revision if len(rows) > limit else None,
    }


def _json_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    raise TypeError(f"Unsupported report JSON value: {type(value).__name__}")


async def read_report_for_interview(db: AsyncSession, iid: str) -> Report | None:
    return await repository.by_interview(db, iid)


async def read_report_by_id(db: AsyncSession, report_id: str) -> Report | None:
    return await repository.by_id(db, report_id)


async def ensure_report(db: AsyncSession, interview: Interview) -> None:
    from app.modules.jobs.service import enqueue

    if await repository.by_interview(db, interview.id):
        return
    report = Report(id=uuid7(), interview_id=interview.id, status="generating")
    repository.add_report(db, report)
    await db.flush()
    await enqueue(db, "report", interview.id, resource_version=1)


async def invalidate_report(db: AsyncSession, interview: Interview) -> bool:
    from app.modules.jobs.service import enqueue

    report = await repository.by_interview(db, interview.id)
    if report is None:
        return False
    await save_report_snapshot(db, report, interview)
    report.revision += 1
    report.status = "generating"
    report.error = None
    await enqueue(db, "report", interview.id, resource_version=report.revision)
    return True


async def validate_report_job(db: AsyncSession, iid: str, version: int) -> bool:
    report = await repository.by_interview(db, iid)
    interview = await interviews.get_record(db, iid)
    return bool(
        report
        and interview
        and (interview.deleted_at is None)
        and (report.status == "generating")
        and (report.revision == version)
    )


async def execute_report_job(iid: str, version: int, payload: dict[str, Any]) -> None:
    await generate_report(iid, version)


async def fail_report_job(db: AsyncSession, iid: str, version: int) -> None:
    await repository.fail_report_job(db, iid, version)


async def export_personal_data(db: AsyncSession, user_id: str, data: dict[str, Any], files) -> None:
    from app.modules.accounts.service import serialize_record

    records = {record["id"]: record for record in data.setdefault("interviews", [])}
    for report in await repository.export_reports(db, user_id):
        record = records.get(report.interview_id)
        if record is None:
            record = {"id": report.interview_id}
            data["interviews"].append(record)
        record["report"] = serialize_record(
            report,
            (
                "status",
                "report_scope",
                "overall_score",
                "grade",
                "summary",
                "coverage",
                "dimensions",
                "strengths",
                "improvements",
                "question_reviews",
                "speech_metrics",
                "next_steps",
                "rubric_version",
                "evaluator_version",
                "revision",
                "created_at",
            ),
        )
        record["report_snapshots"] = [
            serialize_record(
                snapshot,
                ("id", "revision", "payload", "evidence_versions", "config_snapshot", "created_at"),
            )
            for snapshot in await repository.export_snapshots(db, report.id)
        ]
    data["feedback"] = [
        serialize_record(item, ("target_type", "target_id", "rating", "comment", "created_at"))
        for item in await repository.export_feedback(db, user_id)
    ]


async def clear_personal_data(db: AsyncSession, user_id: str) -> list:
    await repository.delete_personal_reports(db, user_id)
    return []
