from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re
import secrets
import uuid
from contextlib import aclosing
from datetime import timedelta
from pathlib import Path
from time import monotonic
from typing import Any, Literal

from anyio import ClosedResourceError
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session
from app.core.errors import AppError
from app.core.principals import Actor as User
from app.core.security import aware, decrypt_secret, encrypt_secret, utcnow, uuid7
from app.integrations.llm.gateway import Gateway
from app.integrations.llm.prompt_versions import PROMPT_VERSIONS
from app.integrations.speech.provider import _audio_valid
from app.modules.accounts.service import refresh_user
from app.modules.interviews.domain.capabilities import (
    build_capability_snapshot,
    enrich_plan,
    observe_capability_depth,
    project_memory,
    project_question_error,
    required_reserve_sec,
    select_next_topic,
)
from app.modules.interviews.domain.depth import (
    DEPTH_INSTRUCTIONS,
    apply_question_depth,
    runtime_depth_plan,
    select_depth_probe,
)
from app.modules.interviews.domain.depth_calibration import calibration_matches
from app.modules.interviews.domain.dialogue import TurnCompletion, checked_action
from app.modules.interviews.domain.focused_practice import practice_plan
from app.modules.interviews.domain.grounding import (
    GROUNDING_VERSION,
    build_source_catalog,
    grounded_plan_example,
    question_basis,
    question_grounding_error,
    validate_plan_grounding,
)
from app.modules.interviews.domain.knowledge import apply_knowledge_plan, knowledge_context
from app.modules.interviews.domain.rules import (
    build_plan,
    completion_check,
    mark_asked,
    new_progress,
    record_assessments,
    validate_plan,
)
from app.modules.interviews.domain.schemas import Judgement, Outline, outline_validation_feedback
from app.modules.interviews.domain.session_clock import (
    block,
    clock_snapshot,
    effective_elapsed,
    elapsed_since,
    tick,
    unblock,
)
from app.modules.interviews.models import (
    AnswerAttempt,
    AnswerRevision,
    Interview,
    InterviewTurn,
    TaskSubmission,
)
from app.modules.jobs.service import cancel_for_resources
from app.modules.model_config.service import (
    SpeechSettings,
    SpeechSynthesisInput,
    config_snapshot,
    get_config,
    routes_snapshot,
)
from app.modules.positions import service as positions
from app.modules.resumes import service as resumes
from app.modules.resumes.service import redact_structure
from app.modules.settings.service import get_setting

from . import ports, repository
from .access_service import (
    owned as owned,
)
from .contracts import AudioUpload, ConnectionClosed, DeferredCall, FileDownload, SessionChannel
from .domain.artifacts import changed_code_lines
from .domain.capabilities import register_builtin_card_loader as register_builtin_card_loader
from .domain.context import compact_interviewer_payload
from .domain.depth import comparable_depth_profile as comparable_depth_profile
from .domain.focused_practice import topic_dimensions as topic_dimensions
from .domain.metrics import (
    percentile as percentile,
)
from .domain.metrics import (
    summarize_events as summarize_events,
)
from .domain.questions import checked_question, is_complete_question, simple_intent
from .domain.rewrites import REWRITE_VERSION as REWRITE_VERSION
from .domain.rewrites import grounded_rewrite as grounded_rewrite
from .domain.rules import LABELS as LABELS
from .domain.rules import aggregate_dimensions as aggregate_dimensions
from .domain.rules import grade_score as grade_score
from .domain.rules import report_scope as report_scope
from .domain.schemas import Evaluation as Evaluation
from .evidence_views import (
    effective_turns as effective_turns,
)
from .evidence_views import (
    evidence_versions as evidence_versions,
)
from .metrics_service import (
    collect_events as collect_events,
)
from .metrics_service import (
    get_metrics as get_metrics,
)
from .metrics_service import (
    record_event as record_event,
)
from .metrics_service import (
    session_metrics as session_metrics,
)
from .personal_data_service import (
    cleanup_expired_audio as cleanup_expired_audio,
)
from .personal_data_service import (
    clear_personal_data as clear_personal_data,
)
from .personal_data_service import (
    export_personal_data as export_personal_data,
)
from .presentation import (
    coverage_summary as coverage_summary,
)
from .presentation import (
    json_serializable as json_serializable,
)
from .presentation import (
    public_interview as public_interview,
)
from .presentation import (
    public_turn as public_turn,
)
from .presentation import (
    revision_output as revision_output,
)
from .presentation import (
    task_view as task_view,
)
from .runtime import completion_locks as _completion_locks
from .runtime import connections as _connections
from .runtime import disconnects as _disconnects
from .runtime import generating as _generating
from .runtime import locks as _locks
from .runtime import send_locks as _send_locks
from .runtime import tickets as _tickets
from .schemas import (
    AppendInput,
    CompletionInput,
    CompletionOutput,
    InterviewInput,
    ResolveInput,
    ResumeInput,
    RevisionInput,
    TaskInput,
    TaskOutput,
    TicketInput,
)
from .schemas import TurnOutput as TurnOutput

ACTIVE = ("preparing", "ready", "in_progress")
TERMINAL = ("completed", "abandoned", "cancelled", "expired", "failed")


def topic_knowledge_cards(plan: dict[str, Any], topic: dict[str, Any]) -> list[dict[str, Any]]:
    selected = set(topic.get("knowledge_card_ids", []))
    return [
        card
        for card in plan.get("capability_snapshot", {}).get("knowledge_cards", [])
        if card["id"] in selected
    ][:4]


def closing_seconds(interview: Interview) -> int:
    return int((interview.outline or {}).get("closing_sec", min(180, interview.duration_min * 6)))


def bump(interview: Interview, cp: dict[str, Any]) -> None:
    cp["session_version"] = int(cp.get("session_version", 0)) + 1
    interview.resource_version += 1
    interview.engine_checkpoint = cp


async def queue_job(db: AsyncSession, kind: str, interview: Interview) -> None:
    from app.modules.jobs.service import enqueue

    await enqueue(db, kind, interview.id, resource_version=interview.resource_version)


async def dispatch_jobs() -> None:
    from app.modules.jobs.service import dispatch_pending

    await dispatch_pending()


async def create_interview(
    body: InterviewInput, db: AsyncSession, user: User, idempotency_key: str | None = None
):
    async with _locks["create:" + user.id]:
        active = await repository.active_for_user(db, user.id)
        fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
        if active:
            if (
                idempotency_key
                and active.input_snapshot.get("idempotency_key") == idempotency_key
                and (active.input_snapshot.get("request_hash") == fingerprint)
            ):
                return public_interview(active)
            raise AppError(
                409,
                "INTERVIEW_ALREADY_ACTIVE",
                "你有一场还没完成的面试，可以继续或结束那一场",
                {"interview_id": active.id, "status": active.status},
            )
        if idempotency_key:
            existing = (await repository.for_user(db, user.id)).all()
            for previous in existing:
                if previous.input_snapshot.get("idempotency_key") == idempotency_key:
                    if previous.input_snapshot.get("request_hash") != fingerprint:
                        raise AppError(409, "CONTENT_CONFLICT", "相同请求标识不能用于不同设置")
                    return public_interview(previous)
        target = await positions.get_target(db, body.job_target_id, user.id)
        if not target:
            raise AppError(404, "NOT_FOUND", "没有找到目标岗位")
        resume = await resumes.get_resume(db, body.resume_id, user.id) if body.resume_id else None
        if body.resume_id and (not resume):
            raise AppError(404, "NOT_FOUND", "没有找到这份简历")
        if resume and resume.parse_status != "confirmed":
            raise AppError(409, "RESUME_NOT_CONFIRMED", "请先核对并确认简历解析结果")
        routes = await routes_snapshot(db)
        position = (
            await positions.get_position(db, target.position_id) if target.position_id else None
        )
        snapshot = {
            "title": target.title,
            "category": position.category if position else "其他",
            "company": target.company,
            "jd_text": target.jd_text,
            "job_parsed": copy.deepcopy(target.parsed),
            "position_id": target.position_id,
            "position": {
                k: getattr(position, k) for k in ("name", "description", "skills", "default_jd")
            }
            if position
            else None,
            "resume": redact_structure(copy.deepcopy(resume.parsed)) if resume else None,
            "resume_name": resume.file_name if resume else None,
            "resume_version": resume.version if resume else None,
            "recruitment_stage": body.recruitment_stage,
            "rubric_version": "rubric_v2",
            "idempotency_key": idempotency_key,
            "request_hash": fingerprint,
            "preferences": copy.deepcopy(user.settings),
        }
        snapshot.update(
            session_kind=body.session_kind,
            experience_mode=body.experience_mode,
            strategy_version="technical_v3",
            evidence_version="revisions_v1",
            dialogue_version="semantic_v1",
            difficulty=body.difficulty,
            duration_min=body.duration_min,
            type=body.type,
        )
        if body.session_kind == "focused_practice":
            source_report = (
                (await ports.report_lifecycle().by_id(db, body.source_report_id))
                if body.source_report_id
                else None
            )
            source_interview = (
                await owned(db, source_report.interview_id, user.id) if source_report else None
            )
            steps = source_report.next_steps if source_report else []
            if (
                not source_interview
                or not source_report
                or source_report.status != "ready"
                or (body.practice_target_index is None)
                or (body.practice_target_index >= len(steps))
            ):
                raise AppError(409, "PRACTICE_NOT_READY", "请从已生成报告的练习建议创建专项练习")
            if body.job_target_id != source_interview.job_target_id:
                raise AppError(422, "VALIDATION_FAILED", "专项练习应沿用来源报告的岗位")
            try:
                focused_plan = practice_plan(
                    source_interview.outline, steps[body.practice_target_index], body.duration_min
                )
            except ValueError as exc:
                raise AppError(422, "PRACTICE_NOT_READY", str(exc)) from exc
            snapshot.update(
                source_report_id=source_report.id,
                practice_target=focused_plan["practice_target"],
                source_outline=copy.deepcopy(source_interview.outline),
                knowledge_snapshot=copy.deepcopy(
                    source_interview.input_snapshot.get("knowledge_snapshot", {})
                ),
            )
        elif body.knowledge_base_ids or body.question_ids:
            from app.modules.knowledge.service import build_knowledge_snapshot

            snapshot["knowledge_snapshot"] = await build_knowledge_snapshot(
                db,
                user.id,
                body.knowledge_base_ids,
                body.question_ids,
                body.use_question_bank,
                target.title + " " + target.jd_text,
                body.difficulty,
            )
            snapshot["use_question_bank"] = body.use_question_bank
        snapshot["source_catalog"] = build_source_catalog(snapshot)
        snapshot["capability_snapshot"] = build_capability_snapshot(snapshot, routes["judge"])
        from app.modules.model_config.service import capability_snapshot

        raw_speech = await get_setting(db, "speech_settings", {})
        saved_speech = SpeechSettings.model_validate(
            {k: v for k, v in raw_speech.items() if k in SpeechSettings.model_fields}
        ).model_dump()
        routes["speech_settings"] = saved_speech
        snapshot["speech_capabilities"] = capability_snapshot(saved_speech)
        from app.modules.model_config.service import resolve_speech_provider

        for speech_kind in ("asr", "tts"):
            if saved_speech[speech_kind] == "openai":
                try:
                    speech_route = await resolve_speech_provider(db, speech_kind)
                    speech_route["api_key_enc"] = encrypt_secret(speech_route.pop("api_key"))
                    if speech_kind == "asr":
                        speech_route["transport"] = saved_speech.get("asr_transport", "batch")
                        speech_route["realtime_model"] = saved_speech.get(
                            "asr_realtime_model", "gpt-4o-mini-transcribe"
                        )
                    routes[speech_kind] = speech_route
                except AppError as speech_error:
                    routes[speech_kind] = {"unavailable": speech_error.code}
        snapshot["source_catalog"] = build_source_catalog(snapshot)
        snapshot["grounding_version"] = GROUNDING_VERSION
        interview = Interview(
            **body.model_dump(
                exclude={
                    "session_kind",
                    "experience_mode",
                    "source_report_id",
                    "practice_target_index",
                    "knowledge_base_ids",
                    "question_ids",
                    "use_question_bank",
                }
            ),
            id=uuid7(),
            user_id=user.id,
            input_snapshot=snapshot,
            model_routes_snapshot=routes,
            prompt_versions=copy.deepcopy(PROMPT_VERSIONS),
            engine_checkpoint={"session_version": 1, "event_seq": 0, "elapsed_ms": 0},
        )
        repository.add_record(db, interview)
        try:
            await db.flush()
            await queue_job(db, "outline", interview)
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise AppError(409, "INTERVIEW_ALREADY_ACTIVE", "你已经有一场未结束的面试") from exc
    await dispatch_jobs()
    return public_interview(interview)


async def prepare_interview(iid: str, expected_version: int | None = None) -> None:
    async with async_session() as db:
        interview = await repository.get_record(db, iid)
        if not interview or interview.status != "preparing" or interview.deleted_at:
            return
        version = interview.resource_version
        if expected_version is not None and version != expected_version:
            return
        payload: dict[str, Any] = {
            k: copy.deepcopy(interview.input_snapshot.get(k))
            for k in (
                "title",
                "category",
                "jd_text",
                "job_parsed",
                "position",
                "resume",
                "recruitment_stage",
            )
        }
        payload.update(
            type=interview.type,
            duration_min=interview.duration_min,
            persona=interview.persona,
            difficulty=interview.difficulty,
            skills=(payload.get("job_parsed") or {}).get("skills")
            or (payload.get("position") or {}).get("skills")
            or [],
        )
        focused = interview.input_snapshot.get("session_kind") == "focused_practice"
        payload["capability_snapshot"] = interview.input_snapshot.get("capability_snapshot", {})
        knowledge = interview.input_snapshot.get("knowledge_snapshot", {})
        payload["study_material"] = knowledge_context(knowledge, {})
        payload["output_schema"] = Outline.model_json_schema()
        payload["schema_example"] = (
            practice_plan(
                interview.input_snapshot["source_outline"],
                interview.input_snapshot["practice_target"],
                interview.duration_min,
                interview.id,
            )
            if focused
            else build_plan(
                interview.type,
                interview.duration_min,
                interview.persona,
                payload["title"],
                payload["skills"],
            )
        )
        catalog = interview.input_snapshot.get("source_catalog") or build_source_catalog(
            interview.input_snapshot
        )
        grounded = interview.input_snapshot.get("grounding_version") == GROUNDING_VERSION
        if grounded:
            payload["source_catalog"] = catalog
            payload["schema_example"] = grounded_plan_example(payload["schema_example"], catalog)
        if not focused and interview.input_snapshot.get("strategy_version") == "technical_v3":
            payload["schema_example"] = enrich_plan(
                payload["schema_example"], interview.input_snapshot
            )
            payload["schema_example"].pop("capability_snapshot", None)
            for planned_topic in payload["schema_example"]["topics"]:
                planned_topic.pop("task", None)
        gateway = Gateway()
        error = None
        plan = None
        validation_failures = []
        for _attempt in range(3):
            try:
                plan = (
                    copy.deepcopy(payload["schema_example"])
                    if focused
                    else await gateway.json(
                        interview.model_routes_snapshot["planner"],
                        "planner",
                        payload,
                        max_attempts=1,
                    )
                )
                plan = Outline.model_validate(plan).model_dump()
                if interview.input_snapshot.get("evidence_version") == "revisions_v1":
                    plan["evidence_version"] = "revisions_v1"
                if plan.get("flow_version") != "natural_v2" or plan["assessment_plan"][
                    "version"
                ] not in ("plan_v2", "plan_v3", "focused_v1"):
                    raise ValueError("大纲须保留 natural_v2 流程和 plan_v2 考察清单版本")
                if not focused:
                    if interview.input_snapshot.get("strategy_version") == "technical_v3":
                        plan = enrich_plan(plan, interview.input_snapshot)
                    plan = apply_knowledge_plan(plan, knowledge)
                    if interview.input_snapshot.get("use_question_bank") and (
                        not any(t.get("bank_question_id") for t in plan["topics"])
                    ):
                        raise ValueError(
                            "题库没有匹配本场题型的已启用题目，请补充题目或关闭题库选项"
                        )
                    validate_plan(plan, interview.type, interview.duration_min, interview.persona)
                if grounded and (not focused):
                    if plan.get("grounding_version") != GROUNDING_VERSION:
                        raise ValueError("新大纲须保留 sources_v1 来源校验版本")
                    validate_plan_grounding(plan, catalog)
                error = None
                break
            except ValidationError as exc:
                error, feedback = outline_validation_feedback(exc)
                payload["validation_error"] = feedback
                validation_failures.append({"attempt": _attempt + 1, "detail": feedback})
            except (AppError, ValueError, TypeError, KeyError) as exc:
                error = (
                    exc.message
                    if isinstance(exc, AppError)
                    else str(exc)[:300]
                    if isinstance(exc, ValueError)
                    else "面试大纲结构不完整，自动修正后仍未通过校验，请重新创建面试。"
                )
                payload["validation_error"] = error
                if isinstance(exc, AppError) and exc.code == "MODEL_OUTPUT_LIMIT":
                    break
        async with _locks[iid]:
            await repository.refresh_record(db, interview)
            if (
                interview.resource_version != version
                or interview.status != "preparing"
                or interview.deleted_at
            ):
                return
            values: dict[str, Any] = {
                "usage": {"calls": gateway.calls, "total_tokens": gateway.used_tokens}
            }
            if validation_failures:
                values["usage"]["planner_validation_errors"] = validation_failures
            if error or not plan:
                values.update(
                    status="failed",
                    error_message=error or "面试大纲未生成，请检查模型配置",
                    resource_version=version + 1,
                )
            else:
                values.update(
                    outline=plan,
                    assessment_plan=plan["assessment_plan"],
                    status="ready",
                    engine_checkpoint={
                        **interview.engine_checkpoint,
                        "phase": "opening",
                        "turn_state": "awaiting_answer",
                        "progress": new_progress(plan),
                        "topic_index": -1,
                        "topic_total": len(plan["topics"]),
                        "topic_count_started": 0,
                        "question_text": "",
                        "pending_action": None,
                        "used_tokens": gateway.used_tokens,
                    },
                )
            await repository.save_preparation(db, iid, version, values)
            await db.commit()


async def list_interviews(
    db: AsyncSession,
    user: User,
    cursor: str | None = None,
    limit: int = 50,
    type: str | None = None,
    position_id: str | None = None,
    status: str | None = None,
):
    records = await repository.list_interviews(
        db, user.id, cursor, limit, type, position_id, status
    )
    results = []
    for interview in records[:limit]:
        report = await ports.report_lifecycle().by_interview(db, interview.id)
        results.append(public_interview(interview, report))
    return {
        "items": results,
        "next_cursor": records[limit - 1].id if len(records) > limit else None,
    }


async def get_interview(iid: str, db: AsyncSession, user: User):
    interview = await owned(db, iid, user.id)
    if (
        interview.status == "ready"
        and (utcnow() - aware(interview.created_at)).total_seconds() > 86400
    ):
        interview.status = "expired"
        interview.resource_version += 1
        await db.commit()
    return public_interview(interview, await ports.report_lifecycle().by_interview(db, iid))


async def transcript(iid: str, db: AsyncSession, user: User):
    await owned(db, iid, user.id)
    turns = (await repository.ordered_turns(db, iid)).all()
    return {"items": [public_turn(t) for t in await effective_turns(db, turns)]}


async def finish(
    db: AsyncSession, interview: Interview, reason: str = "user_end", abandoned: bool = False
) -> None:
    if interview.status in TERMINAL:
        return
    cp = copy.deepcopy(interview.engine_checkpoint)
    tick(interview, cp)
    interview.status = (
        "abandoned" if abandoned else "completed" if interview.started_at else "cancelled"
    )
    interview.ended_at = utcnow()
    interview.end_reason = reason
    unblock(interview, cp)
    cp["phase"] = "closing"
    cp["turn_state"] = "ended"
    cp["pending_action"] = None
    cp["clock_at"] = None
    if cp.get("stream_turn_id"):
        interrupted_turn = await repository.get_turn(db, cp["stream_turn_id"])
        if interrupted_turn:
            interrupted_turn.interrupted = True
    attempt_id = cp.get("attempt_id")
    if attempt_id:
        attempt = await repository.get_attempt(db, attempt_id)
        if attempt and attempt.status == "active":
            attempt.status = "cancelled"
    bump(interview, cp)
    await cancel_for_resources(db, [interview.id], kind="outline")
    if interview.started_at:
        await ports.report_lifecycle().ensure(db, interview)


async def cancel_interview(iid: str, db: AsyncSession, user: User):
    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        if interview.status not in ("preparing", "ready", "failed", "cancelled", "expired"):
            raise AppError(409, "INVALID_STATE", "进行中的面试请使用结束面试")
        if interview.status not in ("cancelled", "expired"):
            interview.status = "cancelled"
            interview.resource_version += 1
            await cancel_for_resources(db, [iid])
            await db.commit()
        return public_interview(interview)


async def end_interview(iid: str, db: AsyncSession, user: User):
    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        await finish(db, interview)
        await db.commit()
    await dispatch_jobs()
    await emit(
        iid,
        "session.completed",
        {
            "interview_id": iid,
            "end_reason": interview.end_reason,
            "report_status": "generating" if interview.started_at else None,
        },
    )
    return public_interview(interview)


async def delete_interview(iid: str, db: AsyncSession, user: User):
    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        if interview.status in ACTIVE:
            raise AppError(409, "INVALID_STATE", "请先结束或放弃这场面试再删除")
        turns = (await repository.turns(db, iid)).all()
        for turn in turns:
            if turn.audio_key:
                (settings.data_dir / turn.audio_key).unlink(missing_ok=True)
        await cancel_for_resources(db, [iid])
        await repository.remove_record(db, interview)
        await db.commit()


async def ws_ticket(iid: str, body: TicketInput, db: AsyncSession, user: User):
    interview = await owned(db, iid, user.id)
    if interview.status in TERMINAL:
        raise AppError(409, "INVALID_STATE", "这场面试已经结束")
    for token in list(_tickets):
        if _tickets[token]["expires"] < utcnow():
            del _tickets[token]
    token = secrets.token_urlsafe(32)
    _tickets[token] = {
        "iid": iid,
        "user_id": user.id,
        "purpose": body.purpose,
        "expires": utcnow() + timedelta(seconds=60),
    }
    return {"ticket": token}


async def emit(iid: str, event: str, data: dict[str, Any]) -> None:
    socket = _connections.get(iid)
    if not socket:
        return
    async with _send_locks[iid]:
        async with _locks[iid]:
            async with async_session() as db:
                interview = await repository.get_record(db, iid)
                if not interview or interview.deleted_at:
                    return
                cp = copy.deepcopy(interview.engine_checkpoint)
                seq = cp.get("event_seq", 0) + 1
                cp["event_seq"] = seq
                interview.engine_checkpoint = cp
                await db.commit()
        try:
            await socket.send_event({"type": event, "seq": seq, "data": data})
        except (RuntimeError, ConnectionClosed, ClosedResourceError):
            pass


async def snapshot(iid: str, invalidate_active: bool = False) -> dict[str, Any]:
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.deleted_at:
                raise AppError(404, "NOT_FOUND", "没有找到这场面试")
            cp = copy.deepcopy(interview.engine_checkpoint)
            attempt = (
                await repository.get_attempt(db, cp.get("attempt_id"))
                if cp.get("attempt_id")
                else None
            )
            if (
                invalidate_active
                and attempt
                and (attempt.status == "active")
                and (interview.input_snapshot.get("strategy_version") != "technical_v3")
                and (interview.input_snapshot.get("session_kind") != "focused_practice")
            ):
                attempt.status = "invalidated"
                cp["turn_state"] = "awaiting_answer"
                cp["attempt_status"] = "invalidated"
                bump(interview, cp)
                await db.commit()
            turns = (await repository.ordered_turns(db, iid)).all()
            turns = await effective_turns(db, turns)
            index = int(cp.get("topic_index", -1))
            return {
                **clock_snapshot(interview, cp),
                "current_task": task_view(interview, cp),
                "pending_control": cp.get("pending_control"),
                "dialogue_version": interview.input_snapshot.get("dialogue_version"),
                "thinking_until": cp.get("thinking_until"),
                "thinking_extensions": cp.get("thinking_extensions", 0),
                "finalization_deadline": cp.get("finalization_deadline"),
                "clarification_text": cp.get("clarification_text"),
                "closing_after_reply": cp.get("closing_after_reply", False),
                "experience_mode": interview.input_snapshot.get("experience_mode", "practice"),
                "session_kind": interview.input_snapshot.get("session_kind", "interview"),
                "interview_id": iid,
                "status": interview.status,
                "phase": cp.get("phase", "opening"),
                "turn_state": cp.get("turn_state", "awaiting_answer"),
                "session_version": cp.get("session_version", 1),
                "current_turn_id": cp.get("current_turn_id"),
                "question_text": cp.get("question_text", ""),
                "question_kind": cp.get("question_kind", "opening"),
                "attempt_id": attempt.id if attempt else None,
                "attempt_status": attempt.status if attempt else cp.get("attempt_status"),
                "candidate_turn_id": attempt.candidate_turn_id
                if attempt
                else cp.get("candidate_turn_id"),
                "transcript": [json_serializable(public_turn(t)) for t in turns],
                "elapsed_ms": effective_elapsed(interview),
                "duration_min": interview.duration_min,
                "topic_index": max(1, index + 1),
                "topic_total": cp.get("topic_total", 0),
                "answer_mode": interview.answer_mode,
                "coverage_summary": coverage_summary(interview),
                "pending_action": cp.get("pending_action")
                or ("evidence_review" if cp.get("evidence_rejudge_topics") else None),
                "waiting_started_at": cp.get("waiting_started_at"),
                "retry_deadline": cp.get("retry_deadline"),
                "error_message": interview.error_message,
            }


async def question(
    db: AsyncSession,
    interview: Interview,
    cp: dict[str, Any],
    text: str,
    kind: str,
    topic_id: str | None,
) -> InterviewTurn:
    last_seq = await repository.last_turn_seq(db, interview.id)
    turn = InterviewTurn(
        id=uuid7(),
        interview_id=interview.id,
        seq=(last_seq or 0) + 1,
        role="interviewer",
        topic_id=topic_id,
        kind=kind,
        content=text,
    )
    repository.add_turn(db, turn)
    cp.update(
        current_turn_id=turn.id,
        question_text=text,
        question_kind=kind,
        turn_state="awaiting_answer",
        pending_action=None,
        replay_count=0,
        attempt_id=None,
        attempt_status=None,
        awaiting_at=utcnow().isoformat(),
        no_input_reminded=False,
        answer_limit_reminded=False,
        thinking_requests=0,
        thinking_until=None,
        thinking_extensions=0,
        clarification_text=None,
        playback_id=None,
        playback_state="idle",
    )
    if topic_id:
        mark_asked(cp["progress"], interview.outline, topic_id)
    unblock(interview, cp)
    tick(interview, cp)
    bump(interview, cp)
    await db.flush()
    return turn


async def emit_question(iid: str, turn_id: str, text: str, kind: str, version: int) -> None:
    for offset in range(0, len(text), 12):
        await emit(
            iid,
            "question.delta",
            {
                "turn_id": turn_id,
                "text": text[offset : offset + 12],
                "kind": kind,
                "session_version": version,
            },
        )
        await asyncio.sleep(0.012)
    await emit(
        iid,
        "question.done",
        {"turn_id": turn_id, "text": text, "kind": kind, "session_version": version},
    )
    await emit(iid, "session.state", {"turn_state": "awaiting_answer", "session_version": version})


async def start_session(iid: str, data: dict[str, Any] | None = None) -> None:
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.status != "ready":
                raise AppError(409, "INVALID_STATE", "面试还没准备好，或已经开始")
            if (utcnow() - aware(interview.created_at)).total_seconds() > 86400:
                interview.status = "expired"
                await db.commit()
                raise AppError(409, "INVALID_STATE", "这场面试已过期，请重新创建")
            data = data or {}
            if data.get("answer_mode") in ("voice", "text"):
                interview.answer_mode = data["answer_mode"]
            if isinstance(data.get("save_audio"), bool):
                input_snapshot = copy.deepcopy(interview.input_snapshot)
                input_snapshot["preferences"] = {
                    **input_snapshot.get("preferences", {}),
                    "save_audio": data["save_audio"],
                }
                interview.input_snapshot = input_snapshot
            interview.status = "in_progress"
            interview.started_at = utcnow()
            cp = copy.deepcopy(interview.engine_checkpoint)
            cp["clock_at"] = utcnow().isoformat()
            cp["phase"] = "opening"
            if interview.input_snapshot.get("session_kind") == "focused_practice":
                cp["phase"] = "topics"
                topic = interview.outline["topics"][0]
                cp["progress"]["topics"][topic["id"]]["started_elapsed_ms"] = 0
                cp.update(
                    pending_action="interviewer",
                    pending_topic_id=topic["id"],
                    topic_index=0,
                    pending_generation={
                        "action": "question",
                        "topic": topic,
                        "kind": "question",
                        "fallback": topic["seed_question"],
                    },
                )
                block(interview, cp, "generation")
                bump(interview, cp)
                await db.commit()
                schedule_advance(iid)
                return
            opening = "你好，很高兴和你交流。请先简单介绍一下自己，重点聊聊与这个岗位相关的经历。"
            turn = await question(db, interview, cp, opening[:120], "opening", None)
            await db.commit()
            version = cp["session_version"]
    await emit_question(iid, turn.id, turn.content, "opening", version)


async def begin_answer(iid: str, data: dict[str, Any], client_msg_id: str) -> dict[str, Any]:
    try:
        attempt_id = str(uuid.UUID(str(data.get("attempt_id", ""))))
    except ValueError as exc:
        raise AppError(422, "VALIDATION_FAILED", "作答标识无效") from exc
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.status != "in_progress":
                raise AppError(409, "INVALID_STATE", "当前无法开始作答")
            cp = copy.deepcopy(interview.engine_checkpoint)
            existing = await repository.get_attempt(db, attempt_id)
            if existing:
                if existing.interview_id != iid or existing.question_turn_id != data.get(
                    "question_turn_id"
                ):
                    raise AppError(409, "STALE_ATTEMPT", "这次作答标识已失效，请同步面试状态")
                if existing.status == "committed":
                    return accepted(existing, cp, client_msg_id)
                if existing.status != "active":
                    raise AppError(409, "STALE_ATTEMPT", "这次作答已失效，请重新开始")
                return {
                    "client_msg_id": client_msg_id,
                    "question_turn_id": existing.question_turn_id,
                    "attempt_id": existing.id,
                    "session_version": cp["session_version"],
                }
            if (
                cp.get("turn_state") not in ("awaiting_answer", "thinking")
                or data.get("question_turn_id") != cp.get("current_turn_id")
                or data.get("session_version") != cp.get("session_version")
            ):
                raise AppError(409, "VERSION_CONFLICT", "面试状态已更新，请同步后开始回答")
            if cp.get("closing_after_reply"):
                raise AppError(409, "INVALID_STATE", "本场已进入收尾")
            task = task_view(interview, cp)
            if task and task["state"] in ("presented", "working"):
                raise AppError(409, "TASK_SUBMISSION_REQUIRED", "请在任务工作区提交分析")
            mode = data.get("mode", "text")
            if mode not in ("text", "voice"):
                raise AppError(422, "VALIDATION_FAILED", "作答方式无效")
            attempt = AnswerAttempt(
                id=attempt_id,
                interview_id=iid,
                question_turn_id=cp["current_turn_id"],
                session_version=cp["session_version"] + 1,
                mode=mode,
                status="active",
            )
            repository.add_attempt(db, attempt)
            interview.answer_mode = mode
            unblock(interview, cp)
            cp.update(
                thinking_until=None,
                answer_started_elapsed_ms=effective_elapsed(interview, cp),
                finalization_deadline=None,
                finalizing_attempt_id=None,
                retry_finalization_deadline=None,
                answer_recovery_deadline=None,
                turn_state="answering",
                attempt_id=attempt_id,
                attempt_status="active",
                answer_started_at=utcnow().isoformat(),
            )
            tick(interview, cp)
            bump(interview, cp)
            await db.commit()
            return {
                "client_msg_id": client_msg_id,
                "question_turn_id": attempt.question_turn_id,
                "attempt_id": attempt_id,
                "session_version": cp["session_version"],
            }


def accepted(attempt: AnswerAttempt, cp: dict[str, Any], client_msg_id: str) -> dict[str, Any]:
    return {
        "client_msg_id": client_msg_id,
        "question_turn_id": attempt.question_turn_id,
        "attempt_id": attempt.id,
        "candidate_turn_id": attempt.candidate_turn_id,
        "session_version": cp["session_version"],
    }


async def submit_answer(
    iid: str, data: dict[str, Any], client_msg_id: str
) -> tuple[dict[str, Any], bool]:
    text = data.get("text")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1500:
        raise AppError(422, "VALIDATION_FAILED", "回答需要 1~1500 字")
    text = text.strip()
    content_hash = hashlib.sha256(text.encode()).hexdigest()
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.deleted_at:
                raise AppError(404, "NOT_FOUND", "没有找到这场面试")
            cp = copy.deepcopy(interview.engine_checkpoint)
            attempt = (
                await repository.get_attempt(db, data.get("attempt_id"))
                if data.get("attempt_id")
                else None
            )
            if (
                not attempt
                or attempt.interview_id != iid
                or attempt.question_turn_id != data.get("question_turn_id")
            ):
                raise AppError(409, "STALE_ATTEMPT", "这次回答已失效，请同步面试状态")
            if attempt.status == "committed":
                if attempt.content_hash != content_hash:
                    raise AppError(
                        409, "CONTENT_CONFLICT", "这次回答已保存，不能用不同内容重复提交"
                    )
                return (accepted(attempt, cp, client_msg_id), False)
            if (
                attempt.status != "active"
                or cp.get("attempt_id") != attempt.id
                or interview.status != "in_progress"
            ):
                raise AppError(409, "STALE_ATTEMPT", "这次回答已失效，请重新开始")
            incoming_version = data.get("session_version")
            if incoming_version != cp.get("session_version") and (
                not (
                    isinstance(incoming_version, int)
                    and attempt.session_version <= incoming_version <= cp.get("session_version", 0)
                    and (cp.get("attempt_id") == attempt.id)
                )
            ):
                raise AppError(409, "VERSION_CONFLICT", "面试状态已更新，请先同步回答是否保存")
            from datetime import datetime

            recovery = cp.get("answer_recovery_deadline")
            if recovery and utcnow() >= aware(datetime.fromisoformat(recovery)):
                raise AppError(
                    409, "ANSWER_RECOVERY_EXPIRED", "作答恢复时间已到，已保留的草稿可用于下一次练习"
                )
            source = data.get("source", "typed")
            deadline = cp.get("retry_finalization_deadline") or cp.get("finalization_deadline")
            if (
                source == "server_asr"
                and deadline
                and (utcnow() >= aware(datetime.fromisoformat(deadline)))
            ):
                raise AppError(
                    409,
                    "ASR_FINALIZATION_EXPIRED",
                    "本次转写超过收尾窗口，请重试转写或核对后提交已有文字",
                )
            if source not in ("typed", "browser_asr", "server_asr"):
                raise AppError(422, "VALIDATION_FAILED", "回答来源无效")
            last_seq = await repository.last_turn_seq(db, iid)
            interviewer_turn = await repository.get_turn(db, attempt.question_turn_id)
            tick(interview, cp)
            duration_ms = min(max(0, int(data.get("duration_ms") or 0)), 240000)
            if not duration_ms and cp.get("answer_started_at"):
                from datetime import datetime

                duration_ms = min(
                    240000,
                    max(
                        0,
                        int(
                            (
                                utcnow() - aware(datetime.fromisoformat(cp["answer_started_at"]))
                            ).total_seconds()
                            * 1000
                        ),
                    ),
                )
            turn = InterviewTurn(
                id=uuid7(),
                interview_id=iid,
                seq=(last_seq or 0) + 1,
                role="candidate",
                topic_id=interviewer_turn.topic_id if interviewer_turn else None,
                question_turn_id=attempt.question_turn_id,
                attempt_id=attempt.id,
                kind="answer",
                content=text,
                input_mode=attempt.mode,
                source=source,
                audio_ms=duration_ms if attempt.mode == "voice" else None,
                asr_meta={
                    "evidence_version": interview.input_snapshot.get("evidence_version"),
                    "duration_ms": duration_ms,
                    "time_basis": "answer_total",
                    "reliable": True,
                },
            )
            repository.add_turn(db, turn)
            block(interview, cp, "judge")
            attempt.status = "committed"
            attempt.candidate_turn_id = turn.id
            attempt.content_hash = content_hash
            cp.update(
                turn_state="judging",
                attempt_status="committed",
                candidate_turn_id=turn.id,
                pending_action="judge",
                pending_answer_id=turn.id,
                thinking_until=None,
                finalization_deadline=None,
                retry_finalization_deadline=None,
                answer_recovery_deadline=None,
            )
            bump(interview, cp)
            await db.commit()
            return (accepted(attempt, cp, client_msg_id), True)


async def cancel_answer(
    iid: str, data: dict[str, Any], client_msg_id: str
) -> tuple[str, dict[str, Any]]:
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.deleted_at:
                raise AppError(404, "NOT_FOUND", "没有找到这场面试")
            cp = copy.deepcopy(interview.engine_checkpoint)
            attempt = (
                await repository.get_attempt(db, data.get("attempt_id"))
                if data.get("attempt_id")
                else None
            )
            if (
                not attempt
                or attempt.interview_id != iid
                or attempt.question_turn_id != data.get("question_turn_id")
            ):
                raise AppError(409, "STALE_ATTEMPT", "这次作答标识无效")
            if attempt.status == "committed":
                return ("answer.accepted", accepted(attempt, cp, client_msg_id))
            if attempt.status == "active":
                if data.get("session_version") != cp.get("session_version"):
                    raise AppError(409, "VERSION_CONFLICT", "请同步状态后取消作答")
                attempt.status = "cancelled"
                cp.update(
                    turn_state="awaiting_answer",
                    attempt_status="cancelled",
                    finalization_deadline=None,
                    answer_recovery_deadline=None,
                )
                unblock(interview, cp)
                bump(interview, cp)
                await db.commit()
            return (
                "answer.cancelled",
                {
                    "client_msg_id": client_msg_id,
                    "attempt_id": attempt.id,
                    "session_version": cp["session_version"],
                },
            )


async def conversation_context(
    db: AsyncSession, iid: str, topic_id: str | None, answer: InterviewTurn | None
) -> dict[str, Any]:
    turns = await repository.context_turns(db, iid, answer.seq if answer else None)
    interview = await repository.get_record(db, iid)
    if (getattr(interview, "input_snapshot", None) or {}).get("evidence_version") == "revisions_v1":
        turns = await effective_turns(db, turns)
    questions = {t.id: t for t in turns if t.role == "interviewer" and t.content.strip()}
    valid = [
        t
        for t in turns
        if t.content.strip()
        and t.kind not in ("meta", "no_input", "control")
        and (t.role == "interviewer" or t.question_turn_id in questions)
    ]
    introduction = next(
        (
            t.content
            for t in valid
            if t.role == "candidate"
            and t.question_turn_id is not None
            and (questions[t.question_turn_id].kind == "opening")
        ),
        "",
    )
    history = [
        {
            "id": t.id,
            "turn_id": t.id,
            "topic_id": t.topic_id,
            "revision": getattr(t, "revision", 1),
            "role": t.role,
            "kind": t.kind,
            "content": t.content,
        }
        for t in valid
    ]
    earlier_answers = {
        t.topic_id: {"turn_id": t.id, "topic_id": t.topic_id, "content": t.content[:500]}
        for t in valid
        if t.role == "candidate" and t.topic_id and (t.topic_id != topic_id)
    }
    current = questions.get(answer.question_turn_id) if answer and answer.question_turn_id else None
    source_turns = [
        t
        for t in valid
        if t.role == "candidate"
        and t.kind in ("answer", "supplement", "self_correction")
        and (simple_intent(t.content) == "answer")
        and ((t.judge or {}).get("intent") not in ("skip", "replay", "meta", "end"))
    ]
    source_ids = {t.id for t in source_turns[-12:]}
    candidate_sources = [
        {
            "id": f"answer:{t.id}",
            "kind": "answer",
            "topic_id": t.topic_id,
            "revision": getattr(t, "revision", 1),
            "text": t.content,
        }
        for t in source_turns
        if t.topic_id in (None, topic_id) or t.id in source_ids
    ]
    return {
        "introduction": introduction,
        "current_question": current.content if current else "",
        "topic_history": [
            h for h, t in zip(history, valid, strict=True) if topic_id and t.topic_id == topic_id
        ],
        "memory_history": history,
        "recent_history": history[-12:],
        "earlier_answers": list(earlier_answers.values())[-8:],
        "asked_questions": [t.content for t in valid if t.role == "interviewer"][-40:],
        "candidate_sources": candidate_sources,
    }


def follow_up_probe(
    topic: dict[str, Any],
    state: dict[str, Any],
    judgement: dict[str, Any],
    motivation_missing: bool = False,
) -> dict[str, Any] | None:
    used = set(state.get("used_probe_ids", [])) | set(state.get("addressed_probe_ids", []))
    available = [p for p in topic["probe_points"] if p["id"] not in used]
    if motivation_missing:
        motivation = next(
            (p for p in available if re.search("岗位|兴趣|方向|动机|规划", p["goal"])), None
        )
        if motivation:
            return motivation
    suggested = judgement.get("follow_up_probe_id")
    return next((p for p in available if p["id"] == suggested), next(iter(available), None))


def probe_question(probe: dict[str, Any], topic: dict[str, Any], used: list[str]) -> str:
    for text in (probe.get("fallback_question", ""), probe.get("goal", "")):
        question = checked_question(text, "", follow_up=True)
        if question and is_complete_question(question) and (question not in used):
            return question
    defaults = {
        "project_deep_dive": [
            "这部分里，哪项工作是你独立完成的？",
            "你负责的这部分是怎样实现的？",
            "当时还考虑过哪种方案？",
            "你做过哪一个具体测试？",
        ],
        "knowledge": ["能用一个简单例子说明吗？", "这个方法在什么情况下不适用？"],
        "scenario": ["你选择先查这里的依据是什么？", "找到可疑原因后，你会做什么测试？"],
        "behavioral": ["当时你具体做了什么？", "你采取行动后，事情有了什么变化？"],
        "motivation": ["哪段学习或实践经历让你对这个方向产生兴趣？"],
        "career": ["你准备通过什么具体行动提高这项能力？"],
    }
    return next((q for q in defaults.get(topic["type"], []) if q not in used), "")


def generation_fallback(generation: dict[str, Any], asked: list[str]) -> str:
    if generation["action"] == "candidate_qa":
        return checked_question(generation.get("fallback", ""), "具体安排需要和 HR 确认。", qa=True)
    topic = generation.get("topic") or {}
    followup = generation["kind"] == "follow_up"
    basis = generation.get("question_basis") or {}
    catalog = generation.get("grounding_sources") or []
    candidates = [generation.get("fallback", "")]
    if not followup and topic.get("type") == "scenario":
        candidates[0] = (
            candidates[0] if re.search("假设|假如|如果", candidates[0]) else "假设" + candidates[0]
        )
    if followup and topic:
        candidates.extend(probe_question(p, topic, asked) for p in topic.get("probe_points", []))
    else:
        defaults = {
            "project_deep_dive": "你刚才提到的经历，主要解决什么问题？",
            "knowledge": "你对这个岗位的哪项基础技术最熟悉？",
            "scenario": "假设刚才的功能开始间歇报错，你会先查哪里？",
            "behavioral": "请讲一次合作中出现分歧的具体经历。",
            "motivation": "你为什么选择这个岗位方向？",
            "career": "你接下来最想补哪项能力？",
        }
        candidates.append(defaults.get(str(topic.get("type", "")), "你最近做过哪项相关实践？"))
    candidates.extend(["你能讲一个具体例子吗？", "刚才这部分里，你觉得最难的一步是什么？"])
    return next(
        (
            q
            for raw in candidates
            if (q := checked_question(raw, "", followup))
            and is_complete_question(q)
            and (q not in asked)
            and (not question_grounding_error(q, basis, catalog))
        ),
        "这部分你还有哪一点想补充？",
    )


async def advance(iid: str) -> None:
    """Generate outside the lock; conditional writes refuse late results after end/delete."""
    async with async_session() as db:
        interview = await repository.get_record(db, iid)
        if not interview or interview.status != "in_progress" or interview.deleted_at:
            return
        cp = copy.deepcopy(interview.engine_checkpoint)
        if cp.get("evidence_rejudge_topics"):
            await refresh_revised_evidence(iid)
            await repository.refresh_record(db, interview)
            cp = copy.deepcopy(interview.engine_checkpoint)
            if cp.get("evidence_rejudge_topics"):
                return
        if cp.get("pending_action") == "interviewer":
            await generate_pending(iid)
            return
        if cp.get("pending_action") != "judge":
            return
        version = interview.resource_version
        saved_answer = (
            await repository.get_turn(db, cp.get("pending_answer_id"))
            if cp.get("pending_answer_id")
            else None
        )
        if not saved_answer:
            return
        effective_answer = saved_answer
        if (getattr(interview, "input_snapshot", None) or {}).get(
            "evidence_version"
        ) == "revisions_v1":
            effective_answer = (await effective_turns(db, [saved_answer]))[0]
        answer = effective_answer.content
        question_turn = await repository.get_turn(db, saved_answer.question_turn_id)
        phase = cp.get("phase", "opening")
        topic = next(
            (t for t in interview.outline["topics"] if t["id"] == saved_answer.topic_id), None
        )
        intent = "skip" if saved_answer.kind == "no_input" else simple_intent(answer)
        gateway = Gateway()
        judge_started = monotonic()
        judge_called = False
        judgement: dict[str, Any] = {
            "intent": intent,
            "assessments": [],
            "suggested_action": "next",
        }
        context = await conversation_context(db, iid, topic["id"] if topic else None, saved_answer)
        depth_record = cp.get("question_depths", {}).get(saved_answer.question_turn_id, {})
        semantic_enabled = (getattr(interview, "input_snapshot", None) or {}).get(
            "dialogue_version"
        ) == "semantic_v1"
        confirmed_answer = bool((saved_answer.asr_meta or {}).get("semantic_confirmed_answer"))
        dialogue_targets = []
        if semantic_enabled and (not confirmed_answer) and (intent == "answer"):
            dialogue_targets = await action_context(db, interview, saved_answer)
        if cp.get("pending_action") == "judge" and topic and (intent == "answer"):
            judge_called = True
            started = monotonic()
            try:
                judgement = await gateway.json(
                    interview.model_routes_snapshot["judge"],
                    "judge",
                    {
                        "answer": answer,
                        "dialogue_version": "semantic_v1"
                        if semantic_enabled and (not confirmed_answer)
                        else None,
                        "candidate_targets": dialogue_targets,
                        "answer_revision": getattr(effective_answer, "revision", 1),
                        "question_depth": depth_record,
                        "knowledge_cards": topic_knowledge_cards(interview.outline, topic or {}),
                        "study_material": knowledge_context(
                            interview.input_snapshot.get("knowledge_snapshot", {}), topic or {}
                        ),
                        "project_memory": project_memory(
                            context["memory_history"],
                            topic,
                            interview.input_snapshot.get("source_catalog", []),
                        ),
                        "task_submission": cp.get("task_states", {})
                        .get(topic["id"], {})
                        .get("submission"),
                        "topic": topic,
                        "question": question_turn.content if question_turn else "",
                        "current_question": context["current_question"],
                        "topic_history": context["topic_history"],
                        "question_basis": cp.get("question_bases", {}).get(
                            question_turn.id if question_turn else "", {}
                        ),
                        "points": [
                            p
                            for p in interview.assessment_plan["points"]
                            if p["id"] in topic["assessment_point_ids"]
                        ],
                        "question_stage": "project_intro"
                        if topic["type"] == "project_deep_dive"
                        and question_turn is not None
                        and (question_turn.kind == "question")
                        else "topic",
                        "recruitment_stage": interview.recruitment_stage,
                    },
                )
                judgement = Judgement.model_validate(judgement).model_dump()
            except (AppError, ValueError, TypeError) as exc:
                error: dict[str, Any] = {
                    "code": exc.code if isinstance(exc, AppError) else "MODEL_OUTPUT_INVALID",
                    "elapsed_ms": max(0, int((monotonic() - started) * 1000)),
                    "stage": "judge",
                    "model": interview.model_routes_snapshot["judge"].get("model"),
                }
                if isinstance(exc, AppError):
                    status = (exc.details or {}).get("provider_status")
                    if isinstance(status, int):
                        error["provider_status"] = status
                judgement = {
                    "intent": "answer",
                    "assessments": [],
                    "suggested_action": "follow_up",
                    "follow_up_focus": "",
                    "degraded": True,
                    "error": error,
                }
        if semantic_enabled and (not confirmed_answer) and (not topic) and (intent == "answer"):
            try:
                proposal = await gateway.json(
                    interview.model_routes_snapshot["judge"],
                    "semantic_control",
                    {
                        "answer": answer,
                        "question": question_turn.content if question_turn else "",
                        "candidate_targets": dialogue_targets,
                    },
                    max_attempts=1,
                )
                judgement["dialogue_action"] = proposal
            except (AppError, ValueError, TypeError):
                pass
        next_action: tuple[str, Any]
        if judgement.get("intent") in ("skip", "replay"):
            intent = judgement["intent"]
        async with _locks[iid]:
            await repository.refresh_record(db, interview)
            if (
                interview.resource_version != version
                or interview.status != "in_progress"
                or interview.deleted_at
            ):
                return
            cp = copy.deepcopy(interview.engine_checkpoint)
            tick(interview, cp)
            cp["used_tokens"] = int(cp.get("used_tokens", 0)) + gateway.used_tokens
            interview.usage = {
                **(interview.usage or {}),
                "calls": (interview.usage or {}).get("calls", []) + gateway.calls,
                "total_tokens": cp["used_tokens"],
            }
            judgement["evidence_revision"] = getattr(effective_answer, "revision", 1)
            judgement["assessments"] = [
                {**entry, "revision": getattr(effective_answer, "revision", 1)}
                for entry in judgement.get("assessments", [])
                if isinstance(entry, dict)
            ]
            saved_answer.judge = judgement
            if judge_called:
                await record_event(
                    db,
                    iid,
                    "judge",
                    status="failure" if judgement.get("degraded") else "success",
                    duration_ms=int((monotonic() - judge_started) * 1000),
                    attempt_id=saved_answer.attempt_id,
                    question_turn_id=saved_answer.question_turn_id,
                )
            semantic_action = None
            if semantic_enabled and (not confirmed_answer) and (intent == "answer"):
                semantic_action = await prepare_control(
                    db, interview, cp, saved_answer, judgement.get("dialogue_action", {})
                )
            if semantic_action:
                bump(interview, cp)
                await db.commit()
                next_action = ("semantic", {"action": semantic_action})
            elif intent == "thinking":
                saved_answer.kind = "meta"
                requests = int(cp.get("thinking_requests", 0))
                cp.update(
                    turn_state="thinking" if requests < 2 else "awaiting_answer",
                    thinking_until=(utcnow() + timedelta(seconds=30)).isoformat()
                    if requests < 2
                    else None,
                    thinking_requests=min(2, requests + 1),
                    thinking_extensions=min(1, requests),
                    attempt_id=None,
                    attempt_status=None,
                    pending_action=None,
                )
                if requests >= 2:
                    cp["clarification_text"] = "本题的思考时间已延长过一次，可以继续回答。"
                unblock(interview, cp)
                bump(interview, cp)
                await db.commit()
                next_action = ("control", {})
            elif intent == "replay":
                saved_answer.kind = "meta"
                cp["replay_count"] = cp.get("replay_count", 0) + 1
                if not cp.get("waiting_started_at"):
                    tick(interview, cp)
                cp.update(
                    turn_state="awaiting_answer",
                    pending_action=None,
                    attempt_id=None,
                    attempt_status=None,
                )
                unblock(interview, cp)
                bump(interview, cp)
                await db.commit()
                replay = cp["replay_count"] <= 2
                text = (
                    cp.get("question_text", "")
                    if replay
                    else "这道问题可以查看文字后回答，也可以选择跳过。"
                )
                data = {
                    "turn_id": cp.get("current_turn_id"),
                    "text": text,
                    "kind": cp.get("question_kind"),
                    "session_version": cp["session_version"],
                }
                next_action = ("replay", data)
            elif intent == "end":
                await finish(db, interview, "user_end")
                await db.commit()
                next_action = ("end", {"reason": "user_end"})
            else:
                if topic and cp.get("pending_action") == "judge":
                    state = cp["progress"]["topics"][topic["id"]]
                    if judgement.get("degraded"):
                        state["judge_failures"] = int(state.get("judge_failures", 0)) + 1
                    else:
                        state["judge_failures"] = 0
                    if judgement.get("intent") == "answer" and (not judgement.get("degraded")):
                        addressed = set(judgement.get("addressed_probe_ids", []))
                        addressed &= {p["id"] for p in topic["probe_points"]}
                        state["addressed_probe_ids"] = sorted(
                            set(state.get("addressed_probe_ids", [])) | addressed
                        )
                    outcome = (
                        "skipped"
                        if intent == "skip"
                        else "off_topic"
                        if judgement.get("answer_quality") == "off_topic"
                        else "answered"
                    )
                    assessments = judgement.get("assessments", [])
                    if not isinstance(assessments, list):
                        assessments = []
                    if intent == "answer":
                        state["answered_count"] = int(state.get("answered_count", 0)) + 1
                    calibration = (interview.outline.get("capability_snapshot") or {}).get(
                        "calibration", {}
                    )
                    if not calibration_matches(
                        calibration, interview.model_routes_snapshot.get("judge")
                    ):
                        calibration = {**calibration, "automatic_depth_enabled": False}
                    cp["capability_depth"] = observe_capability_depth(
                        cp.get("capability_depth", {}),
                        topic,
                        judgement,
                        getattr(interview, "difficulty", "junior"),
                        calibration,
                        question_record=depth_record,
                        answer_id=saved_answer.id,
                        answer_revision=getattr(effective_answer, "revision", 1),
                        valid_answer=intent == "answer"
                        and saved_answer.kind != "no_input"
                        and (not (saved_answer.asr_meta or {}).get("error"))
                        and ((saved_answer.asr_meta or {}).get("reliable", True) is not False)
                        and any(
                            isinstance(entry, dict)
                            and entry.get("evidence_status") == "sufficient"
                            and (entry.get("point_id") in topic["assessment_point_ids"])
                            and isinstance(entry.get("quote"), str)
                            and entry["quote"].strip()
                            and (entry["quote"] in answer)
                            for entry in assessments
                        ),
                    )
                    memory = project_memory(
                        context["memory_history"],
                        topic,
                        interview.input_snapshot.get("source_catalog", []),
                    )
                    cp.setdefault("project_memory", {})[topic["id"]] = memory
                    if topic["type"] == "project_deep_dive":
                        explained_patterns = {
                            "responsibility": "职责|个人贡献|个人负责",
                            "implementation": "实现细节|具体实现|实现机制",
                            "tradeoff": "方案选择|方案取舍",
                            "validation": "验证方法|验证结果",
                        }
                        explained_probes = {
                            probe["id"]
                            for probe in topic.get("probe_points", [])
                            if any(
                                re.search(explained_patterns[goal], probe["goal"])
                                for goal in memory["explained_goals"]
                                if goal in explained_patterns
                            )
                        }
                        state["addressed_probe_ids"] = sorted(
                            set(state.get("addressed_probe_ids", [])) | explained_probes
                        )
                    record_assessments(
                        cp["progress"],
                        interview.outline,
                        topic["id"],
                        saved_answer.id,
                        answer,
                        [a for a in assessments if isinstance(a, dict)],
                        is_follow_up=question_turn is not None
                        and question_turn.kind == "follow_up",
                        outcome=outcome,
                        revision=getattr(effective_answer, "revision", 1),
                    )
                check = completion_check(interview.outline, cp["progress"])
                depth_plan = runtime_depth_plan(
                    interview.outline, interview.model_routes_snapshot.get("judge")
                )
                elapsed = cp["elapsed_ms"]
                hard_limit = elapsed >= (interview.duration_min * 60 + 180) * 1000
                closing_limit = (
                    elapsed >= (interview.duration_min * 60 - closing_seconds(interview)) * 1000
                )
                if phase == "candidate_qa":
                    cp["qa_count"] = cp.get("qa_count", 0) + 1
                    if (
                        re.sub("[\\s，。！？!?]", "", answer)
                        in ("没有", "没有问题", "没有了", "结束", "谢谢")
                        or intent == "skip"
                        or hard_limit
                    ):
                        if hard_limit and intent == "answer":
                            cp["qa_unanswered_turn_id"] = saved_answer.id
                            cp["qa_reply_status"] = "hard_limit"
                        interview.engine_checkpoint = cp
                        await finish(db, interview, cp.get("completion_reason", "covered"))
                        await db.commit()
                        next_action = ("end", {"reason": interview.end_reason})
                    else:
                        next_action = (
                            "generate",
                            {
                                "action": "candidate_qa",
                                "topic": None,
                                "kind": "candidate_qa",
                                "fallback": "具体安排需要后续和 HR 确认。"
                                + (
                                    "感谢你的交流，本场到这里结束。"
                                    if cp["qa_count"] >= 2
                                    else "你还有其他问题吗？"
                                ),
                                "finish_after_reply": cp["qa_count"] >= 2,
                            },
                        )
                elif hard_limit:
                    reason = "covered" if check["complete"] else "time_limit"
                    await finish(db, interview, reason)
                    await db.commit()
                    next_action = ("end", {"reason": reason})
                elif (
                    (getattr(interview, "input_snapshot", None) or {}).get("session_kind")
                    == "focused_practice"
                    and topic
                    and (not judgement.get("degraded"))
                    and (
                        cp["progress"]["topics"][topic["id"]].get("follow_up_count", 0) >= 2
                        or judgement.get("suggested_action") != "follow_up"
                        or closing_limit
                    )
                ):
                    interview.engine_checkpoint = cp
                    practice_reason = (
                        "practice_completed" if check["complete"] else "practice_insufficient"
                    )
                    await finish(db, interview, practice_reason)
                    await db.commit()
                    next_action = ("end", {"reason": practice_reason})
                elif (check["complete"] or closing_limit) and (
                    getattr(interview, "input_snapshot", None) or {}
                ).get("session_kind") != "focused_practice":
                    cp["phase"] = "candidate_qa"
                    cp["completion_reason"] = "covered" if check["complete"] else "time_limit"
                    cp["qa_count"] = 0
                    cp["qa_started_elapsed_ms"] = cp["elapsed_ms"]
                    turn = await question(
                        db,
                        interview,
                        cp,
                        "接下来是反问环节。关于这个岗位，你有什么想问的吗？",
                        "candidate_qa",
                        None,
                    )
                    await db.commit()
                    next_action = ("ready", {"turn": turn, "version": cp["session_version"]})
                else:
                    current_state: dict[str, Any] = (
                        cp["progress"]["topics"][topic["id"]] if topic else {}
                    )
                    depth_missing = bool(
                        topic
                        and topic.get("depth_required")
                        and (not current_state["depth_satisfied"])
                    )
                    point_missing = bool(
                        topic
                        and any(
                            cp["progress"]["points"][p]["status"] != "sufficient"
                            for p in topic["assessment_point_ids"]
                        )
                    )
                    followups_allowed = bool(
                        topic
                        and current_state["follow_up_count"] < topic["max_follow_ups"]
                        and (
                            elapsed - (current_state.get("started_elapsed_ms") or 0)
                            < topic["time_budget_sec"] * 1000
                        )
                    )
                    if interview.outline.get("strategy_version") == "technical_v3":
                        remaining = (
                            interview.duration_min * 60
                            - closing_seconds(interview)
                            - elapsed // 1000
                        )
                        followups_allowed = (
                            followups_allowed
                            and remaining - required_reserve_sec(interview.outline, cp["progress"])
                            >= 30
                        )
                    motivation_probe_missing = bool(
                        topic
                        and topic["type"] == "scenario"
                        and ("motivation" in topic["target_dimensions"])
                        and (
                            cp["progress"]["points"].get("motivation_core", {}).get("status")
                            != "sufficient"
                        )
                    )
                    if (
                        topic
                        and topic["type"] == "behavioral"
                        and ("motivation" in topic["target_dimensions"])
                        and (
                            cp["progress"]["points"].get("motivation_core", {}).get("status")
                            != "sufficient"
                        )
                    ):
                        motivation_probe_missing = True
                    probe = (
                        follow_up_probe(topic, current_state, judgement, motivation_probe_missing)
                        if topic
                        else None
                    )
                    if topic:
                        probe = select_depth_probe(
                            depth_plan,
                            topic,
                            current_state,
                            cp.get("capability_depth", {}),
                            interview.difficulty,
                            probe,
                            preserve_goal=motivation_probe_missing,
                        )
                    judge_unavailable = int(current_state.get("judge_failures", 0)) >= 2
                    off_topic = judgement.get("answer_quality") == "off_topic"
                    if topic:
                        current_state["off_topic_count"] = (
                            int(current_state.get("off_topic_count", 0)) + 1 if off_topic else 0
                        )
                    requested = judgement.get("suggested_action") == "follow_up"
                    experience_missing = bool(
                        topic
                        and topic["type"] == "project_deep_dive"
                        and any(
                            cp["progress"]["points"][p["id"]]["status"] != "sufficient"
                            for p in interview.assessment_plan["points"]
                            if p["dimension"] == "experience"
                            and p["id"] in topic["assessment_point_ids"]
                        )
                    )
                    need_detail = (
                        depth_missing
                        or experience_missing
                        or motivation_probe_missing
                        or requested
                        or (point_missing and (not current_state.get("assessable")))
                    )
                    need_followup = (
                        intent != "skip"
                        and followups_allowed
                        and (not judge_unavailable)
                        and (int(current_state.get("off_topic_count", 0)) <= 1)
                        and (probe is not None)
                        and need_detail
                    )
                    if need_followup and topic and probe:
                        current_state["follow_up_count"] += 1
                        current_state["used_probe_ids"] = current_state.get(
                            "used_probe_ids", []
                        ) + [probe["id"]]
                        cp["pending_topic_id"] = topic["id"]
                        fallback = probe_question(probe, topic, context["asked_questions"])
                        focus = (
                            probe["goal"]
                            if probe.get("depth")
                            else judgement.get("follow_up_focus") or probe["goal"]
                        )
                        next_action = (
                            "generate",
                            {
                                "action": "follow_up",
                                "topic": topic,
                                "kind": "follow_up",
                                "follow_up_focus": focus,
                                "probe_id": probe["id"],
                                "depth_probe": probe
                                if probe.get("depth")
                                else {"preserve_goal": True}
                                if motivation_probe_missing
                                else None,
                                "fallback": fallback or "你能讲一个具体例子吗？",
                            },
                        )
                    else:
                        if topic:
                            if current_state.get("judge_failures"):
                                cp["progress"]["no_progress_count"] = 0
                            elif not current_state.get("assessable"):
                                cp["progress"]["no_progress_count"] += 1
                            else:
                                cp["progress"]["no_progress_count"] = 0
                        no_progress = cp["progress"]["no_progress_count"]
                        if (
                            no_progress >= 4
                            and cp["progress"].get("difficulty_adjusted")
                            and (interview.outline.get("strategy_version") != "technical_v3")
                        ):
                            await finish(db, interview, "no_progress")
                            await db.commit()
                            next_action = ("end", {"reason": "no_progress"})
                        else:
                            if (
                                no_progress >= 3
                                and (not cp["progress"]["difficulty_adjusted"])
                                and (interview.outline.get("strategy_version") != "technical_v3")
                            ):
                                cp["progress"]["difficulty_adjusted"] = True
                                cp["no_progress_notice"] = (
                                    "接下来将换更基础的问法。你也可以结束并查看已完成内容。"
                                )
                            if interview.outline.get("strategy_version") == "technical_v3":
                                next_topic, selection_reason = select_next_topic(
                                    depth_plan,
                                    cp["progress"],
                                    answer,
                                    max(
                                        0,
                                        interview.duration_min * 60
                                        - closing_seconds(interview)
                                        - elapsed // 1000,
                                    ),
                                    cp.get("capability_depth", {}),
                                    interview.difficulty,
                                )
                                cp.setdefault("selection_history", []).append(selection_reason)
                            else:
                                next_topic = next(
                                    (
                                        t
                                        for t in interview.outline["topics"]
                                        if not cp["progress"]["topics"][t["id"]]["asked"]
                                    ),
                                    None,
                                )
                            if (
                                not next_topic
                                and interview.outline.get("strategy_version") != "technical_v3"
                            ):
                                extended_outline = copy.deepcopy(interview.outline)
                                next_topic = extra_topic(extended_outline, cp["progress"], check)
                                if next_topic:
                                    interview.outline = extended_outline
                            if (
                                not next_topic
                                and interview.outline.get("strategy_version") == "technical_v3"
                            ):
                                cp["phase"] = "candidate_qa"
                                cp["completion_reason"] = (
                                    "time_limit"
                                    if closing_limit
                                    or any(
                                        not state.get("asked")
                                        for state in cp["progress"]["topics"].values()
                                    )
                                    else "coverage_incomplete"
                                )
                                cp["qa_count"] = 0
                                cp["qa_started_elapsed_ms"] = cp["elapsed_ms"]
                                turn = await question(
                                    db,
                                    interview,
                                    cp,
                                    "接下来是反问环节。关于这个岗位，你有什么想问的吗？",
                                    "candidate_qa",
                                    None,
                                )
                                await db.commit()
                                next_action = (
                                    "ready",
                                    {"turn": turn, "version": cp["session_version"]},
                                )
                            elif not next_topic:
                                await finish(db, interview, "coverage_incomplete")
                                await db.commit()
                                next_action = ("end", {"reason": "coverage_incomplete"})
                            else:
                                cp["phase"] = "topics"
                                cp["topic_index"] = next(
                                    (
                                        i
                                        for i, t in enumerate(interview.outline["topics"])
                                        if t["id"] == next_topic["id"]
                                    )
                                )
                                if not next_topic.get("replacement_of"):
                                    cp["progress"]["topics"][next_topic["id"]][
                                        "started_elapsed_ms"
                                    ] = elapsed
                                cp["pending_topic_id"] = next_topic["id"]
                                next_action = (
                                    "generate",
                                    {
                                        "action": "question",
                                        "topic": next_topic,
                                        "kind": "question",
                                        "fallback": next_topic["seed_question"],
                                    },
                                )
            if next_action[0] == "generate":
                block(interview, cp, "generation")
                cp["pending_action"] = "interviewer"
                cp["pending_generation"] = next_action[1]
                bump(interview, cp)
                await db.commit()
                version = interview.resource_version
        action, data = next_action
        if action == "semantic":
            if data["action"] == "clarify":
                await continue_clarification(iid)
            else:
                await emit(iid, "session.snapshot", await snapshot(iid))
            return
        if action == "control":
            await emit(iid, "session.snapshot", await snapshot(iid))
            return
        if action == "end":
            await dispatch_jobs()
            await emit(
                iid,
                "session.completed",
                {"interview_id": iid, "end_reason": data["reason"], "report_status": "generating"},
            )
            return
        if action == "replay":
            await emit(iid, "session.snapshot", await snapshot(iid))
            await emit(iid, "question.done", data)
            return
        if action == "ready":
            await emit_question(
                iid, data["turn"].id, data["turn"].content, data["turn"].kind, data["version"]
            )
            return
        await generate_pending(iid)


class OutputRuleViolation(Exception):
    pass


async def create_stream_turn(iid: str, generation: dict[str, Any]) -> tuple[str, int, int]:
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.deleted_at or interview.status != "in_progress":
                raise AppError(409, "INVALID_STATE", "面试已结束")
            cp = copy.deepcopy(interview.engine_checkpoint)
            previous_id = cp.get("stream_turn_id")
            if previous_id:
                previous = await repository.get_turn(db, previous_id)
                if previous:
                    previous.interrupted = True
            last_seq = await repository.last_turn_seq(db, iid)
            turn = InterviewTurn(
                id=uuid7(),
                interview_id=iid,
                seq=(last_seq or 0) + 1,
                role="interviewer",
                kind=generation["kind"],
                topic_id=generation["topic"]["id"] if generation.get("topic") else None,
                content="",
                interrupted=False,
                supersedes_turn_id=previous_id,
            )
            if generation.get("question_basis"):
                cp["question_bases"] = {
                    **cp.get("question_bases", {}),
                    turn.id: copy.deepcopy(generation["question_basis"]),
                }
                cp["pending_generation"] = copy.deepcopy(generation)
                cp["pending_generation"].pop("grounding_sources", None)
            repository.add_turn(db, turn)
            if not cp.get("waiting_started_at"):
                tick(interview, cp)
            cp["generation_started_at"] = utcnow().isoformat()
            cp.update(
                turn_state="ai_speaking",
                current_turn_id=turn.id,
                stream_turn_id=turn.id,
                question_text="",
                question_kind=generation["kind"],
                attempt_id=None,
                attempt_status=None,
            )
            block(interview, cp, "generation")
            bump(interview, cp)
            await db.commit()
            return (turn.id, interview.resource_version, cp["session_version"])


async def persist_delta(iid: str, turn_id: str, version: int, text: str) -> bool:
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if (
                not interview
                or interview.status != "in_progress"
                or interview.deleted_at
                or (interview.resource_version != version)
            ):
                return False
            cp = copy.deepcopy(interview.engine_checkpoint)
            if cp.get("current_turn_id") != turn_id or cp.get("turn_state") != "ai_speaking":
                return False
            turn = await repository.get_turn(db, turn_id)
            if not turn:
                return False
            turn.content = text
            cp["question_text"] = text
            interview.engine_checkpoint = cp
            await db.commit()
            return True


async def generate_pending(iid: str) -> None:
    async with async_session() as db:
        interview = await repository.get_record(db, iid)
        if not interview or interview.deleted_at or interview.status != "in_progress":
            return
        cp = copy.deepcopy(interview.engine_checkpoint)
        if cp.get("pending_action") != "interviewer" or not cp.get("pending_generation"):
            return
        generation = copy.deepcopy(cp["pending_generation"])
        saved_answer = (
            await repository.get_turn(db, cp.get("pending_answer_id"))
            if cp.get("pending_answer_id")
            else None
        )
        if saved_answer and interview.input_snapshot.get("evidence_version") == "revisions_v1":
            saved_answer = (await effective_turns(db, [saved_answer]))[0]
        topic = generation.get("topic")
        if (
            topic
            and (not topic.get("bank_question_id"))
            and (interview.outline.get("strategy_version") in ("technical_v3", "focused_v1"))
        ):
            depth_plan = runtime_depth_plan(
                interview.outline, interview.model_routes_snapshot.get("judge")
            )
            if not depth_plan.get("capability_snapshot", {}).get("calibration", {}).get(
                "automatic_depth_enabled"
            ) and (generation.get("depth_probe") or {}).get("depth"):
                generation.pop("depth_probe", None)
                generation["follow_up_focus"] = "确认当前回答中尚未解释的一个具体细节。"
                generation["fallback"] = "你刚才提到的做法，第一步会怎样实现？"
            topic, depth_record = apply_question_depth(
                depth_plan,
                topic,
                cp.get("capability_depth", {}),
                interview.difficulty,
                generation["kind"],
                generation.get("depth_probe"),
            )
            generation.update(topic=topic, question_depth=depth_record)
            if depth_record["adapted"]:
                if generation["kind"] == "question":
                    generation["fallback"] = topic["seed_question"]
                elif (generation.get("depth_probe") or {}).get("fallback_question"):
                    generation["fallback"] = generation["depth_probe"]["fallback_question"]
        context = await conversation_context(db, iid, topic["id"] if topic else None, saved_answer)
        state = cp["progress"]["topics"].get(topic["id"], {}) if topic else {}
        catalog = interview.input_snapshot.get("source_catalog") or []
        if topic and interview.outline.get("grounding_version") == GROUNDING_VERSION:
            previous_basis = next(
                (
                    cp.get("question_bases", {})[turn["id"]]
                    for turn in reversed(context["topic_history"])
                    if turn["role"] == "interviewer" and turn["id"] in cp.get("question_bases", {})
                ),
                None,
            )
            grounded_topic = copy.deepcopy(topic)
            if previous_basis:
                grounded_topic["candidate_refs"] = [
                    ref
                    for ref in previous_basis.get("candidate_refs", [])
                    if ref["source_id"].startswith("resume:")
                ]
            if generation["kind"] == "follow_up":
                probe = next(
                    (
                        p
                        for p in topic.get("probe_points", [])
                        if p["id"] == generation.get("probe_id")
                    ),
                    None,
                )
                grounded_topic["question_goal"] = (
                    (generation.get("depth_probe") or probe or {}).get("goal")
                    or generation.get("follow_up_focus")
                    or topic.get("question_goal", "")
                )
            generation["question_basis"] = question_basis(
                grounded_topic, catalog, context["candidate_sources"], generation["kind"]
            )
            generation["grounding_sources"] = catalog + context["candidate_sources"]
        memory = project_memory(context["memory_history"], topic, catalog) if topic else {}
        fallback = generation_fallback(generation, context["asked_questions"])
        if (
            topic
            and topic["type"] == "project_deep_dive"
            and project_question_error(fallback, memory)
        ):
            fallback = next(
                (
                    candidate
                    for candidate in (
                        "你负责的这部分是怎样实现的？",
                        "实现过程中遇到的一个具体困难是什么？",
                        "你做过哪项测试来验证这个实现？",
                    )
                    if candidate not in context["asked_questions"]
                ),
                "你会怎样验证一个尚未测试过的边界情况？",
            )
        generation["fallback"] = fallback
        instructions = {
            "project_deep_dive": "从自我介绍提到的相关经历开始，先问清项目背景或个人职责中的一个点。",
            "knowledge": "切换到岗位基础知识，只问本话题 seed_question 对应的一个概念，不继续上一题的项目追问。",
            "scenario": "进入场景题：按本话题 seed_question 的条件明确说假设，问一个处理动作，不回顾已有项目。",
            "behavioral": "请候选人讲一个具体合作或任务经历，一次只问一件事。",
            "motivation": "只问一个岗位选择或兴趣问题。",
            "career": "只问一个学习或职业计划问题。",
        }
        payload = {
            **context,
            "action": generation["action"],
            "topic": topic,
            "question_stage": "project_intro"
            if topic and topic["type"] == "project_deep_dive" and (generation["kind"] == "question")
            else "topic",
            "question_instruction": "紧接最新 answer 的一个具体表述，问一个尚未解释的细节；历史仅用于防止重复。"
            if generation["kind"] == "follow_up"
            else instructions.get(str((topic or {}).get("type", "")), "依据 JD 回答本次反问。"),
            "follow_up_focus": generation.get("follow_up_focus"),
            "fallback_question": fallback,
            "used_probe_ids": state.get("used_probe_ids", []),
            "addressed_probe_ids": state.get("addressed_probe_ids", []),
            "answer": saved_answer.content if saved_answer else "",
            "jd_text": interview.input_snapshot.get("jd_text"),
            "resume": interview.input_snapshot.get("resume"),
            "title": interview.input_snapshot.get("title"),
            "recruitment_stage": interview.recruitment_stage,
            "difficulty": "junior"
            if cp["progress"].get("difficulty_adjusted")
            else interview.difficulty,
            "question_depth": generation.get("question_depth", {}),
            "depth_instruction": DEPTH_INSTRUCTIONS.get(
                generation.get("question_depth", {}).get("actual_depth"), ""
            ),
            "persona": interview.persona,
            "question_basis": generation.get("question_basis", {}),
            "source_catalog": catalog,
            "knowledge_cards": topic_knowledge_cards(interview.outline, topic or {}),
            "study_material": {
                "sources": knowledge_context(
                    interview.input_snapshot.get("knowledge_snapshot", {}), topic or {}
                )["sources"]
            },
            "project_memory": memory,
            "practice_target": interview.input_snapshot.get("practice_target"),
            "task_submission": cp.get("task_states", {})
            .get((topic or {}).get("id"), {})
            .get("submission"),
            "finish_after_reply": generation.get("finish_after_reply", False),
        }
        if generation["action"] == "candidate_qa":
            payload["candidate_question"] = saved_answer.content if saved_answer else ""
        elif topic and topic.get("task") and (generation["kind"] == "question"):
            payload["question_instruction"] = (
                "给定代码是独立的假设案例，请候选人在工作区阅读材料并提交分析，只问一个目标，不透露参考分析。"
            )
        elif (
            interview.input_snapshot.get("session_kind") == "focused_practice"
            and generation["kind"] == "question"
        ):
            payload["question_instruction"] = (
                "围绕 practice_target 和 source_question 的能力目标提出 seed_question 对应的新场景或新例子，只问一个目标，不引用历史回答。"
            )
        payload = compact_interviewer_payload(payload)
        config = copy.deepcopy(interview.model_routes_snapshot["interviewer"])
        gateway = Gateway()
    if (
        topic
        and topic.get("bank_question_id")
        and (generation["kind"] == "question")
        and (interview.input_snapshot.get("session_kind") != "focused_practice")
    ):
        turn_id, version, session_version = await create_stream_turn(iid, generation)
        invalid = question_grounding_error(
            topic["seed_question"], generation.get("question_basis", {}), catalog
        ) or project_question_error(topic["seed_question"], memory)
        if invalid:
            await publish_generated(
                iid,
                turn_id,
                version,
                session_version,
                generation,
                "",
                gateway,
                AppError(
                    422,
                    "QUESTION_BANK_INVALID",
                    "题库题目包含无法核对的个人经历前提，请将题目改为一般技术问题或明确的假设场景",
                ),
            )
            return
        if not await persist_delta(iid, turn_id, version, topic["seed_question"]):
            return
        await publish_generated(
            iid,
            turn_id,
            version,
            session_version,
            generation,
            topic["seed_question"],
            gateway,
            None,
        )
        return
    failure: AppError | None = None
    text = ""
    turn_id = ""
    version = 0
    session_version = 0
    published = False
    for attempt in range(3):
        turn_id, version, session_version = await create_stream_turn(iid, generation)
        text = ""
        buffer = ""
        try:
            if attempt == 2:
                fallback = checked_question(
                    generation["fallback"],
                    "请说明你负责的工作和验证依据。",
                    generation["kind"] == "follow_up",
                    generation["action"] == "candidate_qa",
                )
                if not await persist_delta(iid, turn_id, version, fallback):
                    return
                text = fallback
                await emit(
                    iid,
                    "question.delta",
                    {
                        "turn_id": turn_id,
                        "text": text,
                        "kind": generation["kind"],
                        "session_version": session_version,
                    },
                )
            else:
                complete = False
                async with aclosing(gateway.stream(config, "interviewer", payload)) as stream:
                    async for delta in stream:
                        if complete:
                            continue
                        buffer += delta
                        while True:
                            match = re.search("[。！？；?!]", buffer)
                            if not match:
                                break
                            sentence, buffer = (buffer[: match.end()], buffer[match.end() :])
                            candidate = text + sentence
                            if (
                                checked_question(
                                    candidate,
                                    "",
                                    generation["kind"] == "follow_up",
                                    generation["action"] == "candidate_qa",
                                )
                                != candidate.strip()
                                or (
                                    generation["kind"] == "question"
                                    and topic is not None
                                    and (topic["type"] == "scenario")
                                    and is_complete_question(candidate)
                                    and (not re.search("假设|假如|如果", candidate))
                                )
                                or question_grounding_error(
                                    candidate,
                                    generation.get("question_basis", {}),
                                    generation.get("grounding_sources", []),
                                )
                                or project_question_error(candidate, memory)
                            ):
                                raise OutputRuleViolation()
                            complete = generation[
                                "action"
                            ] != "candidate_qa" and is_complete_question(candidate)
                            if complete and candidate.strip() in payload["asked_questions"]:
                                raise OutputRuleViolation()
                            if not await persist_delta(iid, turn_id, version, candidate):
                                return
                            text = candidate
                            await emit(
                                iid,
                                "question.delta",
                                {
                                    "turn_id": turn_id,
                                    "text": sentence,
                                    "kind": generation["kind"],
                                    "session_version": session_version,
                                },
                            )
                            if complete:
                                buffer = ""
                                await publish_generated(
                                    iid,
                                    turn_id,
                                    version,
                                    session_version,
                                    generation,
                                    text,
                                    gateway,
                                    None,
                                )
                                published = True
                                break
                if buffer:
                    candidate = text + buffer
                    if (
                        checked_question(
                            candidate,
                            "",
                            generation["kind"] == "follow_up",
                            generation["action"] == "candidate_qa",
                        )
                        != candidate.strip()
                        or (
                            generation["action"] != "candidate_qa"
                            and candidate.strip() in payload["asked_questions"]
                        )
                        or (
                            generation["kind"] == "question"
                            and topic is not None
                            and (topic["type"] == "scenario")
                            and (not re.search("假设|假如|如果", candidate))
                        )
                        or question_grounding_error(
                            candidate,
                            generation.get("question_basis", {}),
                            generation.get("grounding_sources", []),
                        )
                        or project_question_error(candidate, memory)
                    ):
                        raise OutputRuleViolation()
                    if not await persist_delta(iid, turn_id, version, candidate):
                        return
                    text = candidate
                    await emit(
                        iid,
                        "question.delta",
                        {
                            "turn_id": turn_id,
                            "text": buffer,
                            "kind": generation["kind"],
                            "session_version": session_version,
                        },
                    )
                if not text.strip() or (
                    generation["action"] != "candidate_qa" and (not is_complete_question(text))
                ):
                    raise OutputRuleViolation()
            failure = None
            break
        except OutputRuleViolation:
            payload["output_repair"] = (
                "上次发言违规、重复或包含无来源前提。仅依据 question_basis 和有效回答，提一个可回答的新问题，未知状态先确认或明确假设，不输出内部目标；完成问题后停止。"
            )
            continue
        except AppError as exc:
            if (
                text.strip()
                and is_complete_question(text)
                and (generation["action"] != "candidate_qa")
            ):
                failure = None
            else:
                failure = exc
            break
    if published:
        await settle_generation_usage(iid, gateway)
    else:
        await publish_generated(
            iid, turn_id, version, session_version, generation, text, gateway, failure
        )


async def settle_generation_usage(iid: str, gateway: Gateway) -> None:
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.deleted_at:
                return
            usage = copy.deepcopy(interview.usage or {})
            calls = usage.get("calls", [])
            replacements = {c.get("call_id"): c for c in gateway.calls if c.get("call_id")}
            delta = 0
            for index, call in enumerate(calls):
                replacement = replacements.get(call.get("call_id"))
                if replacement:
                    delta += (
                        replacement["input_tokens"]
                        + replacement["output_tokens"]
                        - call["input_tokens"]
                        - call["output_tokens"]
                    )
                    calls[index] = copy.deepcopy(replacement)
            cp = copy.deepcopy(interview.engine_checkpoint)
            cp["used_tokens"] = int(cp.get("used_tokens", 0)) + delta
            usage.update(calls=calls, total_tokens=cp["used_tokens"])
            interview.usage = usage
            interview.engine_checkpoint = cp
            await db.commit()


async def publish_generated(
    iid: str,
    turn_id: str,
    version: int,
    session_version: int,
    generation: dict[str, Any],
    text: str,
    gateway: Gateway,
    failure: AppError | None,
) -> None:
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if (
                not interview
                or interview.deleted_at
                or interview.status != "in_progress"
                or (interview.resource_version != version)
            ):
                return
            cp = copy.deepcopy(interview.engine_checkpoint)
            turn = await repository.get_turn(db, turn_id)
            if not turn:
                return
            cp["used_tokens"] = int(cp.get("used_tokens", 0)) + gateway.used_tokens
            interview.usage = {
                **(interview.usage or {}),
                "calls": (interview.usage or {}).get("calls", []) + gateway.calls,
                "total_tokens": cp["used_tokens"],
            }
            response_source = (
                await repository.get_turn(db, cp.get("pending_answer_id"))
                if cp.get("pending_answer_id")
                else None
            )
            await record_event(
                db,
                iid,
                "question_approval",
                status="failure" if failure else "success",
                duration_ms=elapsed_since(cp.get("generation_started_at")),
                attempt_id=response_source.attempt_id if response_source else None,
                question_turn_id=response_source.question_turn_id if response_source else None,
                response_turn_id=turn_id,
                generation_id=turn_id,
                event_id="approval:" + turn_id,
                response_kind="candidate_qa"
                if generation.get("action") == "candidate_qa"
                else "normal_question",
            )
            if failure:
                turn.interrupted = True
                if generation.get("action") == "candidate_qa":
                    cp["qa_unanswered_turn_id"] = cp.get("pending_answer_id")
                if not cp.get("waiting_started_at"):
                    tick(interview, cp)
                waiting = cp.get("waiting_started_at") or utcnow().isoformat()
                from datetime import datetime

                deadline = (
                    cp.get("retry_deadline")
                    or (aware(datetime.fromisoformat(waiting)) + timedelta(minutes=10)).isoformat()
                )
                cp.update(
                    turn_state="waiting_model",
                    waiting_started_at=waiting,
                    retry_deadline=deadline,
                    clock_at=None,
                    pending_action="interviewer",
                    retrying=False,
                )
                interview.error_message = failure.message
            else:
                if not cp.get("waiting_started_at"):
                    tick(interview, cp)
                unblock(interview, cp)
                cp.update(
                    turn_state="awaiting_answer",
                    closing_after_reply=generation.get("finish_after_reply", False),
                    closing_reply_at=utcnow().isoformat()
                    if generation.get("finish_after_reply")
                    else None,
                    thinking_requests=0,
                    thinking_until=None,
                    thinking_extensions=0,
                    clarification_text=None,
                    playback_id=None,
                    playback_state="idle",
                    pending_action=None,
                    stream_turn_id=None,
                    question_text=text,
                    waiting_started_at=None,
                    retry_deadline=None,
                    retrying=False,
                    clock_at=utcnow().isoformat(),
                    awaiting_at=utcnow().isoformat(),
                    no_input_reminded=False,
                    answer_limit_reminded=False,
                )
                cp["approved_turn_ids"] = cp.get("approved_turn_ids", []) + [turn.id]
                if generation.get("question_depth"):
                    cp.setdefault("question_depths", {})[turn.id] = copy.deepcopy(
                        generation["question_depth"]
                    )
                cp["qa_unanswered_turn_id"] = None
                if turn.topic_id:
                    mark_asked(cp["progress"], interview.outline, turn.topic_id)
                    if generation["kind"] == "follow_up":
                        state = cp["progress"]["topics"][turn.topic_id]
                        state["asked_followups"] = state.get("asked_followups", []) + [text.strip()]
                interview.error_message = None
            bump(interview, cp)
            await db.commit()
            session_version = cp["session_version"]
            coverage = coverage_summary(interview)
    if failure:
        await emit(
            iid,
            "provider.waiting",
            {
                "error_code": failure.code,
                "message": failure.message,
                "pending_action": "interviewer",
                "waiting_started_at": waiting,
                "retry_deadline": deadline,
                "session_version": session_version,
                "answer_saved": True,
            },
        )
        return
    latest = await snapshot(iid)
    async with async_session() as state_db:
        state_interview = await repository.get_record(state_db, iid)
        no_progress_notice = (
            (state_interview.engine_checkpoint or {}).get("no_progress_notice")
            if state_interview
            else None
        )
    if no_progress_notice:
        await emit(
            iid,
            "error",
            {"code": "NO_PROGRESS_NOTICE", "message": no_progress_notice, "retryable": False},
        )
    await emit(iid, "coverage.updated", {**coverage, "session_version": session_version})
    await emit(
        iid,
        "question.done",
        {
            "turn_id": turn_id,
            "text": text,
            "kind": generation["kind"],
            "session_version": session_version,
            "generation_id": turn_id,
            "finish_after_reply": generation.get("finish_after_reply", False),
        },
    )
    latest = await snapshot(iid)
    await emit(
        iid,
        "session.state",
        {
            "turn_state": "awaiting_answer",
            "session_version": session_version,
            "clock_running": latest["clock_running"],
            "system_wait_ms": latest["system_wait_ms"],
            "wall_elapsed_ms": latest["wall_elapsed_ms"],
            "current_task": latest["current_task"],
            "closing_after_reply": latest["closing_after_reply"],
            "phase": latest["phase"],
            "topic_index": latest["topic_index"],
            "topic_total": latest["topic_total"],
            "elapsed_ms": latest["elapsed_ms"],
        },
    )
    if generation.get("finish_after_reply") and latest["answer_mode"] == "text":
        await finish_reply(iid)
    elif (generation.get("topic") or {}).get("task"):
        await emit(iid, "session.snapshot", latest)


def extra_topic(
    plan: dict[str, Any], progress: dict[str, Any], check: dict[str, Any]
) -> dict[str, Any] | None:
    """Bounded pre-generated replacement: no reset of original follow-up budgets."""
    if progress["extra_used"] >= plan["extra_topic_budget"]:
        return None
    unmet_types = [
        g["dimension"] for g in check["unresolved"] if g["reason"] == "topic_type_missing"
    ]
    candidates = [
        t
        for t in plan["topics"]
        if not t.get("replacement_of") and (not unmet_types or t["type"] in unmet_types)
    ]
    already = {t.get("replacement_of") for t in plan["topics"] if t.get("replacement_of")}
    original = next(
        (
            t
            for t in candidates
            if t["id"] not in already
            and (
                not progress["topics"][t["id"]]["assessable"]
                or (not progress["topics"][t["id"]]["depth_satisfied"] and t.get("depth_required"))
            )
        ),
        None,
    )
    if not original:
        return None
    topic = copy.deepcopy(original)
    progress["extra_used"] += 1
    topic["id"] = f"extra_{progress['extra_used']}"
    topic["replacement_of"] = original["id"]
    topic["seed_question"] = f"换一个具体角度，{original['seed_question']}"[:120]
    plan["topics"] = plan["topics"] + [topic]
    progress["topics"][topic["id"]] = {
        "asked": False,
        "assessable": False,
        "follow_up_count": progress["topics"][original["id"]]["follow_up_count"],
        "depth_satisfied": False,
        "outcome": None,
        "started_elapsed_ms": progress["topics"][original["id"]].get("started_elapsed_ms"),
    }
    return topic


async def run_advance(iid: str) -> None:
    completed_answer_id = None
    async with async_session() as db:
        current = await repository.get_record(db, iid)
        if current:
            completed_answer_id = current.engine_checkpoint.get("pending_answer_id")
    try:
        await advance(iid)
    except Exception as exc:
        if isinstance(exc, AppError):
            await emit(iid, "error", {"code": exc.code, "message": exc.message, "retryable": True})
        else:
            import logging

            logging.getLogger(__name__).error("interview_action_failed interview_id=%s", iid)
            await emit(
                iid,
                "error",
                {
                    "code": "SESSION_ERROR",
                    "message": "本轮处理未完成，已保存回答，请重新连接恢复",
                    "retryable": True,
                },
            )
    finally:
        if _generating.get(iid) is asyncio.current_task():
            _generating.pop(iid, None)
        async with async_session() as db:
            current = await repository.get_record(db, iid)
            if (
                current
                and current.status == "in_progress"
                and current.engine_checkpoint.get("pending_action")
                and (current.engine_checkpoint.get("turn_state") != "waiting_model")
            ):
                if current.engine_checkpoint.get("pending_answer_id") != completed_answer_id:
                    schedule_advance(iid)


def schedule_advance(iid: str) -> None:
    existing = _generating.get(iid)
    if existing is None or existing.done():
        _generating[iid] = asyncio.create_task(run_advance(iid))


async def resume_interview(iid: str, body: ResumeInput, db: AsyncSession, user: User):
    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        cp = copy.deepcopy(interview.engine_checkpoint)
        if cp.get("last_resume_request") == body.request_id:
            return public_interview(interview)
        if interview.status != "in_progress" or cp.get("turn_state") != "waiting_model":
            raise AppError(409, "INVALID_STATE", "当前面试没有等待模型恢复")
        if body.session_version != cp.get("session_version"):
            raise AppError(409, "VERSION_CONFLICT", "面试状态已更新，请刷新后重试")
        from datetime import datetime

        if cp.get("retry_deadline") and utcnow() >= aware(
            datetime.fromisoformat(cp["retry_deadline"])
        ):
            await finish(db, interview, "provider_unavailable")
            await db.commit()
        else:
            if body.model_config_id:
                config = await get_config(db, body.model_config_id)
                if not config or not config.last_test or (not config.last_test.get("ok")):
                    raise AppError(409, "MODEL_NOT_CONFIGURED", "请选择测试通过的模型配置")
                routes = copy.deepcopy(interview.model_routes_snapshot)
                history = list(cp.get("model_history", []))
                history.append(
                    {
                        "task": "interviewer",
                        "previous": routes["interviewer"]["id"],
                        "previous_version": routes["interviewer"]["version"],
                        "next": config.id,
                        "next_version": config.version,
                        "at": utcnow().isoformat(),
                    }
                )
                routes["interviewer"] = config_snapshot(config)
                interview.model_routes_snapshot = routes
                cp["model_history"] = history
            cp["last_resume_request"] = body.request_id
            cp["retrying"] = True
            cp["clock_at"] = None
            bump(interview, cp)
            await db.commit()
    if interview.status == "in_progress":
        schedule_advance(iid)
    else:
        await dispatch_jobs()
    return public_interview(interview)


async def check_session_boundary(iid: str) -> None:
    from datetime import datetime

    notice = None
    skipped = False
    reason = None
    state_changed = False
    close_reply = False
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.status != "in_progress" or interview.deleted_at:
                return
            cp = copy.deepcopy(interview.engine_checkpoint)
            elapsed = effective_elapsed(interview, cp)
            task = task_view(interview, cp)
            current_state = cp.get("turn_state")
            if (
                cp.get("playback_state") in ("buffering", "playing")
                and elapsed_since(cp.get("playback_at")) >= 60000
            ):
                cp["playback_state"] = "idle"
                cp["awaiting_at"] = utcnow().isoformat()
                unblock(interview, cp)
                state_changed = True
            if cp.get("closing_after_reply") and elapsed_since(cp.get("closing_reply_at")) >= 60000:
                close_reply = True
            if (
                cp.get("waiting_started_at")
                and cp.get("retry_deadline")
                and (utcnow() >= aware(datetime.fromisoformat(cp["retry_deadline"])))
            ):
                reason = "provider_unavailable"
            elif elapsed >= (interview.duration_min * 60 + 180) * 1000 or (
                interview.started_at
                and (utcnow() - aware(interview.started_at)).total_seconds()
                >= interview.duration_min * 60 + 1800
            ):
                reason = "time_limit"
            elif cp.get("answer_recovery_deadline") and utcnow() >= aware(
                datetime.fromisoformat(cp["answer_recovery_deadline"])
            ):
                reason = "provider_unavailable"
            elif (
                cp.get("phase") == "candidate_qa"
                and current_state == "awaiting_answer"
                and (not cp.get("closing_after_reply"))
                and (cp.get("playback_state") not in ("playing", "buffering"))
                and (
                    elapsed - int(cp.get("qa_started_elapsed_ms", elapsed))
                    >= closing_seconds(interview) * 1000
                )
            ):
                reason = cp.get("completion_reason", "covered")
            elif current_state == "thinking" and elapsed_since(cp.get("thinking_until")) > 0:
                cp.update(
                    turn_state="answering"
                    if cp.get("attempt_status") == "active"
                    else "awaiting_answer",
                    thinking_until=None,
                    awaiting_at=utcnow().isoformat(),
                )
                state_changed = True
            elif current_state == "finalizing_answer":
                deadline = cp.get("retry_finalization_deadline") or cp.get("finalization_deadline")
                if deadline and utcnow() >= aware(datetime.fromisoformat(deadline)):
                    cp["turn_state"] = "recoverable_failure"
                    notice = "识别尚未完成，录音和文字草稿已保留，可重试或提交已有文字。"
                    state_changed = True
            elif task and task["state"] in ("presented", "working"):
                if task["remaining_sec"] <= 0 and (not cp.get("task_timeout_notified")):
                    cp["task_timeout_notified"] = True
                    notice = "本题任务时间已到，请提交已完成的分析，草稿会保留。"
                    state_changed = True
            elif (
                current_state == "awaiting_answer"
                and cp.get("awaiting_at")
                and (cp.get("playback_state") not in ("buffering", "playing"))
            ):
                silent = (
                    utcnow() - aware(datetime.fromisoformat(cp["awaiting_at"]))
                ).total_seconds()
                if silent >= 120:
                    skipped = True
                elif silent >= 60 and (not cp.get("no_input_reminded")):
                    cp["no_input_reminded"] = True
                    notice = "需要再想一下吗？你可以开始回答，也可以跳过当前问题。"
            elif current_state == "answering" and cp.get("answer_started_at"):
                seconds = (
                    (elapsed - cp["answer_started_elapsed_ms"]) / 1000
                    if "answer_started_elapsed_ms" in cp
                    else elapsed_since(cp["answer_started_at"]) / 1000
                )
                if seconds >= 240:
                    if (interview.input_snapshot or {}).get("strategy_version") == "technical_v3":
                        capture_closed(interview, cp)
                        state_changed = True
                    else:
                        skipped = True
                elif seconds >= 210 and (not cp.get("answer_limit_reminded")):
                    cp["answer_limit_reminded"] = True
                    notice = "本次作答还剩 30 秒，请完成并提交回答。"
            if reason:
                await finish(db, interview, reason)
                await db.commit()
            elif skipped:
                old_attempt = (
                    await repository.get_attempt(db, cp.get("attempt_id"))
                    if cp.get("attempt_id")
                    else None
                )
                if old_attempt and old_attempt.status == "active":
                    old_attempt.status = "invalidated"
                last_seq = await repository.last_turn_seq(db, iid)
                target = (
                    await repository.get_turn(db, cp.get("current_turn_id"))
                    if cp.get("current_turn_id")
                    else None
                )
                turn = InterviewTurn(
                    id=uuid7(),
                    interview_id=iid,
                    seq=(last_seq or 0) + 1,
                    role="candidate",
                    question_turn_id=cp.get("current_turn_id"),
                    topic_id=target.topic_id if target else None,
                    kind="no_input",
                    content="本题在等待或作答期限内没有提交回答。",
                    source="system_timeout",
                    judge={"intent": "skip", "assessments": []},
                )
                repository.add_turn(db, turn)
                tick(interview, cp)
                cp.update(
                    turn_state="judging",
                    pending_action="judge",
                    pending_answer_id=turn.id,
                    attempt_id=None,
                    attempt_status=None,
                )
                bump(interview, cp)
                await db.commit()
            elif notice or state_changed:
                bump(interview, cp)
                await db.commit()
    if reason:
        await dispatch_jobs()
        await emit(
            iid,
            "session.completed",
            {"interview_id": iid, "end_reason": reason, "report_status": "generating"},
        )
    elif skipped:
        await emit(
            iid,
            "error",
            {
                "code": "ANSWER_TIMEOUT",
                "message": "这道问题在期限内没有提交回答，已跳过。尚未提交的文字和录音不纳入评价。",
                "retryable": False,
            },
        )
        await emit(iid, "session.snapshot", await snapshot(iid))
        schedule_advance(iid)
    else:
        if state_changed:
            if cp.get("turn_state") == "finalizing_answer":
                await emit(
                    iid,
                    "answer.capture_closed",
                    {
                        "attempt_id": cp.get("attempt_id"),
                        "session_version": cp["session_version"],
                        "finalization_deadline": cp.get("finalization_deadline"),
                    },
                )
            await emit(iid, "session.snapshot", await snapshot(iid))
        if notice:
            await emit(iid, "time.warning", {"message": notice, "remaining_sec": 30})
        if close_reply:
            await finish_reply(iid)


async def session_watchdog(iid: str) -> None:
    while iid in _connections:
        await asyncio.sleep(5)
        await check_session_boundary(iid)


async def disconnected_expiry(iid: str) -> None:
    await asyncio.sleep(600)
    if iid in _connections:
        return
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.status != "in_progress" or interview.deleted_at:
                return
            cp = interview.engine_checkpoint
            if cp.get("turn_state") == "waiting_model":
                await finish(db, interview, "provider_unavailable")
            else:
                await finish(db, interview, "disconnected", abandoned=True)
            await db.commit()
    await dispatch_jobs()


async def interview_socket(socket: SessionChannel, iid: str, ticket: str = ""):
    claim = _tickets.pop(ticket, None)
    if (
        not claim
        or claim["iid"] != iid
        or claim["purpose"] != "interview"
        or (claim["expires"] < utcnow())
    ):
        await socket.close(code=4003)
        return
    async with async_session() as db:
        interview = await repository.get_record(db, iid)
        if not interview or interview.user_id != claim["user_id"] or interview.deleted_at:
            await socket.close(code=4004)
            return
        if interview.status in TERMINAL:
            await socket.close(code=4009)
            return
    previous = _connections.get(iid)
    if previous:
        try:
            await previous.close(code=4001)
        except (RuntimeError, ConnectionClosed):
            pass
    await socket.open()
    _connections[iid] = socket
    expiry = _disconnects.pop(iid, None)
    if expiry:
        expiry.cancel()
    async with _locks[iid]:
        async with async_session() as db:
            current = await repository.get_record(db, iid)
            if current:
                checkpoint = copy.deepcopy(current.engine_checkpoint)
                checkpoint["disconnected_at"] = None
                checkpoint["last_seen_at"] = utcnow().isoformat()
                current.engine_checkpoint = checkpoint
                await db.commit()
    await emit(iid, "session.snapshot", await snapshot(iid, invalidate_active=True))
    snap = await snapshot(iid)
    if snap["pending_action"] and snap["turn_state"] != "waiting_model":
        schedule_advance(iid)
    watchdog = asyncio.create_task(session_watchdog(iid))
    try:
        while True:
            message = await socket.receive_message()
            if message is None:
                break
            if _connections.get(iid) is not socket:
                break
            if isinstance(message, bytes):
                await emit(
                    iid,
                    "error",
                    {
                        "code": "ASR_UNAVAILABLE",
                        "message": "当前语音识别请使用浏览器识别或文字作答",
                        "retryable": False,
                    },
                )
                continue
            try:
                raw = message
                if len(raw) > 20000:
                    raise AppError(422, "VALIDATION_FAILED", "作答消息过长")
                command = json.loads(raw)
                if not isinstance(command, dict):
                    raise AppError(422, "VALIDATION_FAILED", "消息格式无效")
                event = command.get("type")
                data = command.get("data") or {}
                client_id = str(command.get("client_msg_id", ""))[:100]
                if not isinstance(data, dict):
                    raise AppError(422, "VALIDATION_FAILED", "消息数据格式无效")
                if event == "ping":
                    async with _locks[iid]:
                        async with async_session() as db:
                            current = await repository.get_record(db, iid)
                            if current:
                                checkpoint = copy.deepcopy(current.engine_checkpoint)
                                checkpoint["last_seen_at"] = utcnow().isoformat()
                                current.engine_checkpoint = checkpoint
                                await db.commit()
                    await emit(iid, "pong", {"ts": data.get("ts")})
                elif event == "session.start":
                    await start_session(iid, data)
                elif event == "session.resume":
                    await emit(
                        iid, "session.snapshot", await snapshot(iid, invalidate_active=False)
                    )
                elif event == "interview.control":
                    await handle_control(iid, data, client_id)
                elif event == "answer.start":
                    result = await begin_answer(iid, data, client_id)
                    await emit(
                        iid,
                        "answer.accepted" if result.get("candidate_turn_id") else "answer.started",
                        result,
                    )
                elif event == "answer.text":
                    result, should_advance = await submit_answer(iid, data, client_id)
                    await emit(iid, "answer.accepted", result)
                    if should_advance:
                        schedule_advance(iid)
                elif event == "answer.cancel":
                    result_type, result = await cancel_answer(iid, data, client_id)
                    await emit(iid, result_type, result)
                elif event in ("playback.done", "tts.skip"):
                    snap = await snapshot(iid)
                    if (
                        data.get("turn_id") == snap["current_turn_id"]
                        and data.get("session_version") == snap["session_version"]
                    ):
                        await emit(
                            iid,
                            "session.state",
                            {
                                "turn_state": snap["turn_state"],
                                "session_version": snap["session_version"],
                            },
                        )
                elif event == "question.replay":
                    snap = await snapshot(iid)
                    if snap["turn_state"] not in ("awaiting_answer", "answering"):
                        raise AppError(409, "INVALID_STATE", "请等待当前问题或回答处理完成")
                    if data.get("turn_id") != snap["current_turn_id"]:
                        raise AppError(409, "VERSION_CONFLICT", "只能重听当前问题")
                    await emit(
                        iid,
                        "question.done",
                        {
                            "turn_id": snap["current_turn_id"],
                            "text": snap["question_text"],
                            "kind": snap["question_kind"],
                            "session_version": snap["session_version"],
                            "replay": True,
                        },
                    )
                elif event == "session.end":
                    async with _locks[iid]:
                        async with async_session() as db:
                            interview = await repository.get_record(db, iid)
                            if interview:
                                await finish(db, interview)
                                await db.commit()
                    await dispatch_jobs()
                    await emit(
                        iid,
                        "session.completed",
                        {
                            "interview_id": iid,
                            "end_reason": "user_end",
                            "report_status": "generating",
                        },
                    )
                elif event == "answer.end":
                    raise AppError(
                        409, "ASR_UNAVAILABLE", "当前请提交浏览器转写文本，或切换为文字作答"
                    )
                else:
                    raise AppError(422, "UNKNOWN_MESSAGE", "未知的面试操作")
            except (AppError, ValueError, TypeError) as exc:
                await emit(
                    iid,
                    "error",
                    {
                        "code": exc.code if isinstance(exc, AppError) else "VALIDATION_FAILED",
                        "message": exc.message if isinstance(exc, AppError) else "消息格式无效",
                        "retryable": True,
                        "client_msg_id": client_id if "client_id" in locals() else "",
                    },
                )
    except (ConnectionClosed, RuntimeError):
        pass
    finally:
        watchdog.cancel()
        if _connections.get(iid) is socket:
            _connections.pop(iid, None)


async def upload_audio(iid: str, turn_id: str, upload: AudioUpload, db: AsyncSession, user: User):
    interview = await owned(db, iid, user.id)
    if not user.settings.get("save_audio", True) or not interview.input_snapshot.get(
        "preferences", {}
    ).get("save_audio", True):
        raise AppError(409, "AUDIO_SAVING_DISABLED", "录音保存已关闭")
    turn = await repository.candidate_turn(db, iid, turn_id)
    if not turn:
        raise AppError(404, "NOT_FOUND", "没有找到已提交的回答")
    if (utcnow() - aware(turn.created_at)).total_seconds() > settings.audio_retention_days * 86400:
        raise AppError(409, "AUDIO_EXPIRED", "这次回答的录音保存期限已过")
    if (turn.audio_ms or 0) > 240000:
        raise AppError(422, "AUDIO_TOO_LONG", "录音不能超过 4 分钟")
    declared = upload.content_type.split(";")[0]
    if declared not in ("audio/webm", "audio/mp4", "audio/ogg", "audio/wav", "audio/mpeg"):
        raise AppError(422, "FILE_TYPE_NOT_ALLOWED", "录音类型不支持")
    payload = bytearray()
    async for chunk in upload.chunks:
        payload.extend(chunk)
        if len(payload) > 20 * 1024 * 1024:
            raise AppError(422, "FILE_TOO_LARGE", "录音不能超过 20 MB")
    valid = _audio_valid(bytes(payload), declared)
    if not valid:
        raise AppError(422, "FILE_TYPE_NOT_ALLOWED", "录音内容与声明的格式不一致")
    digest = hashlib.sha256(payload).hexdigest()
    async with _locks[iid]:
        await refresh_user(db, user)
        interview = await owned(db, iid, user.id)
        refreshed = await repository.candidate_turn(db, iid, turn_id)
        if not refreshed:
            raise AppError(404, "NOT_FOUND", "这条回答已删除")
        turn = refreshed
        if not user.settings.get("save_audio", True) or not interview.input_snapshot.get(
            "preferences", {}
        ).get("save_audio", True):
            raise AppError(409, "AUDIO_SAVING_DISABLED", "录音保存已关闭")
        if turn.audio_key:
            if Path(turn.audio_key).stem != digest:
                raise AppError(409, "CONTENT_CONFLICT", "该回答已经保存了不同的录音")
            return {"audio_url": f"/api/v1/interviews/{iid}/turns/{turn_id}/audio"}
        extension = {
            "audio/webm": "webm",
            "audio/mp4": "m4a",
            "audio/ogg": "ogg",
            "audio/wav": "wav",
            "audio/mpeg": "mp3",
        }[declared]
        key = f"audio/{iid}/{turn_id}/{digest}.{extension}"
        path = settings.data_dir / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        turn.audio_key = key
        await db.commit()
    return {"audio_url": f"/api/v1/interviews/{iid}/turns/{turn_id}/audio"}


async def download_audio(iid: str, turn_id: str, db: AsyncSession, user: User):
    await owned(db, iid, user.id)
    turn = await repository.turn_in_interview(db, iid, turn_id)
    if not turn or not turn.audio_key:
        raise AppError(404, "NOT_FOUND", "这条回答没有保存录音")
    if (utcnow() - aware(turn.created_at)).total_seconds() > settings.audio_retention_days * 86400:
        (settings.data_dir / turn.audio_key).unlink(missing_ok=True)
        turn.audio_key = None
        await db.commit()
        raise AppError(404, "NOT_FOUND", "录音保存期限已过")
    path = settings.data_dir / turn.audio_key
    if not path.is_file():
        raise AppError(404, "NOT_FOUND", "录音文件不存在")
    return FileDownload(path, {"Cache-Control": "private, max-age=60"})


async def interview_speech_settings(iid: str, db: AsyncSession, user: User):
    interview = await owned(db, iid, user.id)
    saved = interview.model_routes_snapshot.get("speech_settings")
    if saved is None:
        saved = await get_setting(db, "speech_settings", {})
    return SpeechSettings.model_validate(
        {k: v for k, v in saved.items() if k in SpeechSettings.model_fields}
    )


async def frozen_speech_options(
    db: AsyncSession, iid: str, user_id: str, kind: str
) -> dict[str, Any]:
    interview = await owned(db, iid, user_id)
    speech = interview.model_routes_snapshot.get("speech_settings")
    if speech is None:
        return {}
    provider = speech[kind]
    if kind == "tts" and provider == "edge":
        return {"provider": "edge", "voice": speech["edge_voice"], "speed": speech["tts_speed"]}
    if provider != "openai":
        raise AppError(409, "SPEECH_NOT_CONFIGURED", "本场使用浏览器能力或文字，请按本场配置继续")
    saved = copy.deepcopy(interview.model_routes_snapshot.get(kind) or {})
    if not saved or saved.get("unavailable"):
        raise AppError(
            409, "SPEECH_NOT_CONFIGURED", "创建本场时语音服务未配置完成，可以使用文字继续"
        )
    saved["api_key"] = decrypt_secret(saved.pop("api_key_enc", None))
    return {"resolved_config": saved, **({"provider": "openai"} if kind == "tts" else {})}


async def speech_transcription(
    db: AsyncSession,
    user: User,
    content: bytes,
    content_type: str,
    filename: str,
    config_id: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    interview_id: str | None = None,
):
    from app.modules.model_config.service import transcribe

    if interview_id:
        frozen = await frozen_speech_options(db, interview_id, user.id, "asr")
        if frozen:
            return await transcribe(db, content, content_type, filename, **frozen)
    return await transcribe(
        db,
        content,
        content_type,
        filename,
        config_id,
        model=model,
        base_url=base_url,
        api_key=api_key,
    )


async def speech_synthesis(body: SpeechSynthesisInput, db: AsyncSession, user: User):
    from app.modules.model_config.service import synthesize

    if body.interview_id:
        frozen = await frozen_speech_options(db, body.interview_id, user.id, "tts")
        if frozen:
            return await synthesize(db, body.text, **frozen)
    return await synthesize(
        db,
        body.text,
        body.config_id,
        model=body.model,
        voice=body.voice,
        base_url=body.base_url,
        api_key=body.api_key,
        speed=body.speed,
        provider=body.provider,
    )


async def speech_synthesis_stream(body: SpeechSynthesisInput, db: AsyncSession, user: User):
    from app.modules.model_config.service import synthesize_stream

    frozen = (
        await frozen_speech_options(db, body.interview_id, user.id, "tts")
        if body.interview_id
        else {}
    )
    stream, mime = (
        await synthesize_stream(db, body.text, **frozen)
        if frozen
        else await synthesize_stream(
            db,
            body.text,
            body.config_id,
            **body.model_dump(exclude={"text", "config_id", "interview_id"}),
        )
    )
    return (stream, mime)


async def sweep_interviews() -> None:
    """Persistence-based timeout sweeps also apply after process restart."""
    from datetime import datetime

    to_dispatch = False
    async with async_session() as db:
        ids = (await repository.active_ids(db)).all()
    for iid in ids:
        async with _locks[iid]:
            async with async_session() as db:
                interview = await repository.get_record(db, iid)
                if not interview or interview.deleted_at or interview.status not in ACTIVE:
                    continue
                if interview.status in ("preparing", "ready") and utcnow() - aware(
                    interview.created_at
                ) > timedelta(hours=24):
                    interview.status = "expired"
                    interview.resource_version += 1
                    await db.commit()
                    continue
                if interview.status != "in_progress":
                    continue
                cp = interview.engine_checkpoint
                reason = None
                if cp.get("waiting_started_at") and cp.get("retry_deadline"):
                    if utcnow() >= aware(datetime.fromisoformat(cp["retry_deadline"])):
                        reason = "provider_unavailable"
                elif effective_elapsed(interview) >= (interview.duration_min * 60 + 180) * 1000:
                    reason = "time_limit"
                disconnected_at = (
                    cp.get("disconnected_at") or cp.get("last_seen_at") or cp.get("clock_at")
                )
                if (
                    not reason
                    and iid not in _connections
                    and disconnected_at
                    and (
                        utcnow() - aware(datetime.fromisoformat(disconnected_at))
                        >= timedelta(minutes=10)
                    )
                ):
                    reason = "disconnected"
                if reason:
                    await finish(db, interview, reason, abandoned=reason == "disconnected")
                    await db.commit()
                    to_dispatch = True
    if to_dispatch:
        await dispatch_jobs()


async def stop_interview_tasks() -> None:
    tasks = list(_generating.values()) + list(_disconnects.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _generating.clear()
    _disconnects.clear()
    _connections.clear()
    _tickets.clear()
    _locks.clear()
    _send_locks.clear()


async def rebuild_progress(db: AsyncSession, interview: Interview, cp: dict[str, Any]) -> None:
    """Rebuild derived evidence while keeping the already consumed interview budget."""
    plan = interview.outline
    previous = cp.get("progress") or new_progress(plan)
    progress = new_progress(plan)
    for key, value in previous.items():
        if key not in ("points", "topics"):
            progress[key] = copy.deepcopy(value)
    for topic in plan["topics"]:
        tid = topic["id"]
        state = copy.deepcopy(previous.get("topics", {}).get(tid, progress["topics"][tid]))
        state.update(assessable=False, depth_satisfied=False)
        progress["topics"][tid] = state
        if state.get("asked"):
            mark_asked(progress, plan, tid)
    raw = (await repository.ordered_turns(db, interview.id)).all()
    turns = await effective_turns(db, raw)
    questions = {turn.id: turn for turn in turns if turn.role == "interviewer"}
    depth: dict[str, Any] = {}
    for turn in turns:
        if (
            turn.role != "candidate"
            or not turn.topic_id
            or turn.topic_id not in progress["topics"]
            or (not turn.judge)
        ):
            continue
        judgement = turn.judge
        if judgement.get("evidence_revision", 1) != getattr(turn, "revision", 1):
            continue
        question = questions.get(turn.question_turn_id or "")
        entries = [
            {**entry, "revision": getattr(turn, "revision", 1)}
            for entry in judgement.get("assessments", [])
            if isinstance(entry, dict)
        ]
        record_assessments(
            progress,
            plan,
            turn.topic_id,
            turn.id,
            turn.content,
            entries,
            is_follow_up=bool(question and question.kind == "follow_up"),
            outcome="skipped" if judgement.get("intent") == "skip" else "answered",
        )
        addressed = set(judgement.get("addressed_probe_ids", []))
        state = progress["topics"][turn.topic_id]
        state["addressed_probe_ids"] = sorted(set(state.get("addressed_probe_ids", [])) | addressed)
        topic = next(item for item in plan["topics"] if item["id"] == turn.topic_id)
        calibration = plan.get("capability_snapshot", {}).get("calibration", {})
        if not calibration_matches(calibration, interview.model_routes_snapshot.get("judge")):
            calibration = {**calibration, "automatic_depth_enabled": False}
        depth = observe_capability_depth(
            depth,
            topic,
            judgement,
            interview.difficulty,
            calibration,
            question_record=cp.get("question_depths", {}).get(turn.question_turn_id),
            answer_id=turn.id,
            answer_revision=getattr(turn, "revision", 1),
            valid_answer=turn.kind == "answer"
            and turn.source != "system_timeout"
            and (not (turn.asr_meta or {}).get("error"))
            and ((turn.asr_meta or {}).get("reliable", True) is not False)
            and any(
                entry.get("evidence_status") == "sufficient"
                and entry.get("point_id") in topic["assessment_point_ids"]
                and isinstance(entry.get("quote"), str)
                and entry["quote"].strip()
                and (entry["quote"] in turn.content)
                for entry in entries
            ),
        )
    cp["progress"] = progress
    cp["capability_depth"] = depth


async def invalidate_topic(db: AsyncSession, interview: Interview, topic_id: str | None) -> None:
    cp = copy.deepcopy(interview.engine_checkpoint)
    tick(interview, cp)
    topic_ids = [topic_id] if topic_id else [topic["id"] for topic in interview.outline["topics"]]
    turns = (await repository.candidate_turns(db, interview.id)).all()
    for turn in turns:
        if turn.topic_id in topic_ids:
            turn.judge = None
    await db.flush()
    for tid in topic_ids:
        state = cp.get("progress", {}).get("topics", {}).get(tid, {})
        state["addressed_probe_ids"] = []
        for key in ("project_memory", "facts", "capability_depth", "depth_observations"):
            state.pop(key, None)
    for key in ("project_memory", "capability_depth", "depth_observations", "completion_reason"):
        cp.pop(key, None)
    cp["evidence_rejudge_topics"] = sorted(
        set(cp.get("evidence_rejudge_topics", [])) | set(topic_ids)
    )
    cp["evidence_version"] = "revisions_v1"
    interview.input_snapshot = {**interview.input_snapshot, "evidence_version": "revisions_v1"}
    stream = (
        await repository.get_turn(db, cp["stream_turn_id"]) if cp.get("stream_turn_id") else None
    )
    if (
        stream
        and stream.id not in cp.get("approved_turn_ids", [])
        and (
            not stream.content.strip()
            or ("approved_turn_ids" in cp and cp.get("pending_action") == "interviewer")
        )
    ):
        stream.interrupted = True
        cp.pop("stream_turn_id", None)
    pending_generation = cp.get("pending_generation")
    if cp.get("pending_action") == "interviewer" and isinstance(pending_generation, dict):
        pending_generation.pop("question_basis", None)
        pending_generation.pop("grounding_sources", None)
        if pending_generation.get("topic"):
            topic = copy.deepcopy(pending_generation["topic"])
            topic["candidate_refs"] = [
                ref
                for ref in topic.get("candidate_refs", [])
                if not str(ref.get("source_id", "")).startswith("answer:")
            ]
            pending_generation["topic"] = topic
        if pending_generation.get("kind") == "follow_up":
            pending_generation["revision_reserved_probe_id"] = pending_generation.pop(
                "probe_id", None
            )
            pending_generation["follow_up_focus"] = "根据更正后的回答确认尚未解释的一点"
            pending_generation["fallback"] = "根据更正后的说明，你还想补充哪个具体细节？"
        pending_generation["evidence_invalidated"] = True
    await rebuild_progress(db, interview, cp)
    bump(interview, cp)


async def refresh_revised_evidence(iid: str) -> None:
    """One topic-level judgement per changed chain, recoverable from its checkpoint."""
    async with async_session() as db:
        interview = await repository.get_record(db, iid)
        if not interview or interview.deleted_at or interview.status != "in_progress":
            return
        pending = list(interview.engine_checkpoint.get("evidence_rejudge_topics", []))
        for tid in pending:
            await repository.refresh_record(db, interview)
            version = interview.resource_version
            topic = next(
                (topic for topic in interview.outline["topics"] if topic["id"] == tid), None
            )
            raw = (await repository.topic_turns(db, iid, tid)).all()
            turns = await effective_turns(db, raw)
            answers = [turn for turn in turns if turn.role == "candidate" and turn.kind == "answer"]
            if not topic or not answers:
                async with _locks[iid]:
                    await repository.refresh_record(db, interview)
                    if interview.resource_version != version:
                        return
                    cp = copy.deepcopy(interview.engine_checkpoint)
                    cp["evidence_rejudge_topics"] = [
                        value for value in cp.get("evidence_rejudge_topics", []) if value != tid
                    ]
                    bump(interview, cp)
                    await db.commit()
                continue
            gateway = Gateway()
            try:
                result = await gateway.json(
                    interview.model_routes_snapshot["judge"],
                    "judge",
                    {
                        "topic": topic,
                        "knowledge_cards": [
                            card
                            for card in interview.input_snapshot.get("capability_snapshot", {}).get(
                                "knowledge_cards", []
                            )
                            if card.get("id") in topic.get("knowledge_card_ids", [])
                        ][:4],
                        "answer": "\n".join(turn.content for turn in answers),
                        "answers": [
                            {
                                "id": turn.id,
                                "revision": getattr(turn, "revision", 1),
                                "content": turn.content,
                            }
                            for turn in answers
                        ],
                        "topic_history": [
                            {"id": turn.id, "role": turn.role, "content": turn.content}
                            for turn in turns
                            if not turn.interrupted
                        ],
                        "points": [
                            point
                            for point in interview.assessment_plan["points"]
                            if point["id"] in topic["assessment_point_ids"]
                        ],
                        "instruction": "这是更正后的证据重建。按有效回答链判断，每项 assessment 必须含 turn_id、revision 和该回答的原文 quote。技术自我纠正与原回答都保留，不能假装原先没有说错。不要产生新问题。",
                    },
                )
                judgement = Judgement.model_validate(result).model_dump()
            except (AppError, ValueError, TypeError):
                await emit(
                    iid,
                    "error",
                    {
                        "code": "EVIDENCE_REVIEW_PENDING",
                        "message": "更正已保存，相关评价暂未完成，可重连后继续。",
                        "retryable": True,
                    },
                )
                return
            async with _locks[iid]:
                await repository.refresh_record(db, interview)
                if (
                    interview.resource_version != version
                    or interview.status != "in_progress"
                    or interview.deleted_at
                ):
                    return
                for answer in answers:
                    original = next(turn for turn in raw if turn.id == answer.id)
                    entries = []
                    for entry in judgement.get("assessments", []):
                        quote = entry.get("quote", "")
                        if (
                            entry.get("turn_id") == answer.id
                            and entry.get("revision") == getattr(answer, "revision", 1)
                            and quote
                            and (quote in answer.content)
                        ):
                            entries.append(entry)
                    original.judge = {
                        "intent": "answer",
                        "assessments": entries,
                        "evidence_revision": getattr(answer, "revision", 1),
                        "technical_correctness": "unknown",
                        "observed_depth": "concept",
                        "depth_review_note": "整链重审不能把整体正确性归到某个历史问题；等待该能力下一次独立判断。",
                        "addressed_probe_ids": judgement.get("addressed_probe_ids", [])
                        if entries
                        else [],
                    }
                await db.flush()
                cp = copy.deepcopy(interview.engine_checkpoint)
                cp["evidence_rejudge_topics"] = [
                    value for value in cp.get("evidence_rejudge_topics", []) if value != tid
                ]
                cp["used_tokens"] = int(cp.get("used_tokens", 0)) + gateway.used_tokens
                interview.usage = {
                    **(interview.usage or {}),
                    "calls": (interview.usage or {}).get("calls", []) + gateway.calls,
                    "total_tokens": cp["used_tokens"],
                }
                await rebuild_progress(db, interview, cp)
                bump(interview, cp)
                await db.commit()
        async with _locks[iid]:
            await repository.refresh_record(db, interview)
            cp = copy.deepcopy(interview.engine_checkpoint)
            generation = cp.get("pending_generation")
            if (
                cp.get("pending_action") == "interviewer"
                and isinstance(generation, dict)
                and generation.pop("evidence_invalidated", False)
            ):
                topic = generation.get("topic") or {}
                state = cp.get("progress", {}).get("topics", {}).get(topic.get("id"), {})
                reserved = generation.pop("revision_reserved_probe_id", None)
                unavailable = set(state.get("addressed_probe_ids", [])) | set(
                    state.get("used_probe_ids", [])
                ) - {reserved}
                probe = next(
                    (
                        item
                        for item in topic.get("probe_points", [])
                        if item["id"] not in unavailable
                    ),
                    None,
                )
                if generation.get("kind") == "follow_up" and probe:
                    generation.update(
                        probe_id=probe["id"],
                        follow_up_focus=probe["goal"],
                        fallback=probe.get("fallback_question")
                        or "根据更正后的说明，你还想补充哪个具体细节？",
                    )
                    state["used_probe_ids"] = list(
                        dict.fromkeys([*state.get("used_probe_ids", []), probe["id"]])
                    )
                bump(interview, cp)
                await db.commit()
        existing = _generating.get(iid)
        if existing and existing is not asyncio.current_task() and (not existing.done()):
            existing.cancel()
            await asyncio.gather(existing, return_exceptions=True)
        await emit(iid, "session.snapshot", await snapshot(iid))
        if interview.engine_checkpoint.get("pending_action"):
            schedule_advance(iid)


async def revise_answer(
    iid: str, turn_id: str, body: RevisionInput, defer: DeferredCall, db: AsyncSession, user: User
):
    if not body.content.strip():
        raise AppError(422, "EMPTY_ANSWER", "请输入核对后的文字")
    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        turn = await repository.get_turn(db, turn_id)
        if (
            not turn
            or turn.interview_id != iid
            or turn.role != "candidate"
            or (turn.kind != "answer")
        ):
            raise AppError(404, "NOT_FOUND", "没有找到可更正的回答")
        latest = await repository.latest_revision(db, turn_id)
        current = latest.revision if latest else 1
        if (
            latest
            and latest.base_revision == body.base_revision
            and (latest.content == body.content.strip())
            and (latest.source == body.source)
            and (latest.reason == body.reason)
        ):
            return revision_output(latest, interview.engine_checkpoint.get("session_version"))
        if body.base_revision != current:
            raise AppError(
                409,
                "REVISION_CONFLICT",
                "这段回答已有更新，请加载最新文字后再更正",
                {"current_revision": current},
            )
        if (
            body.session_version is not None
            and body.session_version != interview.engine_checkpoint.get("session_version")
        ):
            raise AppError(409, "SESSION_VERSION_CONFLICT", "面试状态已更新，请同步后重试")
        if body.source == "user_confirmed_audio" and (not turn.audio_key):
            raise AppError(422, "AUDIO_UNAVAILABLE", "没有可核对的录音，请标记为用户更正")
        revision = AnswerRevision(
            id=uuid7(),
            turn_id=turn_id,
            revision=current + 1,
            base_revision=current,
            content=body.content.strip(),
            reason=body.reason,
            source=body.source,
        )
        repository.add_revision(db, revision)
        await db.flush()
        await invalidate_topic(db, interview, turn.topic_id)
        report = await ports.report_lifecycle().invalidate(db, interview)
        await db.commit()
        output = revision_output(revision, interview.engine_checkpoint.get("session_version"))
    if interview.status == "in_progress":
        defer(refresh_revised_evidence, iid)
    if report:
        defer(dispatch_jobs)
    return output


async def list_revisions(
    iid: str, turn_id: str, db: AsyncSession, user: User, limit: int = 50, before: int | None = None
):
    await owned(db, iid, user.id)
    turn = await repository.get_turn(db, turn_id)
    if not turn or turn.interview_id != iid or turn.role != "candidate":
        raise AppError(404, "NOT_FOUND", "没有找到这段回答")
    rows = await repository.revisions_page(db, turn_id, before, limit)
    items = [revision_output(row) for row in rows[:limit]]
    if len(rows) <= limit:
        items.append(
            {
                "turn_id": turn.id,
                "revision": 1,
                "base_revision": 1,
                "content": turn.content,
                "reason": "原始提交",
                "source": turn.source or "original",
                "created_at": aware(turn.created_at).isoformat(),
            }
        )
    return {"items": items, "next_cursor": rows[limit - 1].revision if len(rows) > limit else None}


async def append_answer(
    iid: str, body: AppendInput, defer: DeferredCall, db: AsyncSession, user: User
):
    if not body.content.strip():
        raise AppError(422, "EMPTY_ANSWER", "请输入补充内容")
    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        attempt_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"append:{iid}:{body.client_msg_id}"))
        existing = await repository.turn_for_attempt(db, iid, attempt_id)
        if existing:
            if (
                existing.question_turn_id != body.target_question_turn_id
                or existing.content != body.content.strip()
                or existing.source != body.kind
            ):
                raise AppError(409, "IDEMPOTENCY_CONFLICT", "同一提交标识不能对应不同内容")
            return {
                "turn_id": existing.id,
                "question_turn_id": existing.question_turn_id,
                "session_version": interview.engine_checkpoint.get("session_version", 1),
            }
        if interview.status != "in_progress":
            raise AppError(409, "INVALID_STATE", "面试已结束，补写完整回答请使用专项复练")
        if (
            body.session_version is not None
            and body.session_version != interview.engine_checkpoint.get("session_version")
        ):
            raise AppError(409, "SESSION_VERSION_CONFLICT", "面试状态已更新，请同步后重试")
        question = await repository.get_turn(db, body.target_question_turn_id)
        if (
            not question
            or question.interview_id != iid
            or question.role != "interviewer"
            or question.interrupted
        ):
            raise AppError(404, "NOT_FOUND", "没有找到要补充的问题")
        original = await repository.first_answer(db, iid, question.id)
        if not original:
            raise AppError(409, "ANSWER_REQUIRED", "请先提交这道题的回答，再补充或纠正观点")
        last_seq = await repository.last_turn_seq(db, iid)
        turn = InterviewTurn(
            id=uuid7(),
            interview_id=iid,
            seq=(last_seq or 0) + 1,
            role="candidate",
            topic_id=question.topic_id,
            question_turn_id=question.id,
            attempt_id=attempt_id,
            kind="answer",
            content=body.content.strip(),
            input_mode="text",
            source=body.kind,
            asr_meta={"evidence_version": "revisions_v1", "addition_kind": body.kind},
        )
        repository.add_turn(db, turn)
        await db.flush()
        await invalidate_topic(db, interview, question.topic_id)
        await db.commit()
        output = {
            "turn_id": turn.id,
            "question_turn_id": question.id,
            "session_version": interview.engine_checkpoint.get("session_version", 1),
        }
    defer(refresh_revised_evidence, iid)
    return output


def capture_closed(interview: Interview, cp: dict[str, Any]) -> None:
    """The initial deadline belongs to the attempt and survives repeated events/reconnects."""
    if cp.get("finalizing_attempt_id") != cp.get("attempt_id"):
        cp["finalizing_attempt_id"] = cp.get("attempt_id")
        cp["finalization_deadline"] = (utcnow() + timedelta(seconds=20)).isoformat()
        cp["answer_recovery_deadline"] = (utcnow() + timedelta(minutes=10)).isoformat()
    block(interview, cp, "asr_finalizing")
    cp["turn_state"] = "finalizing_answer"


async def finish_reply(iid: str) -> None:
    finished = False
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if (
                interview
                and interview.status == "in_progress"
                and interview.engine_checkpoint.get("closing_after_reply")
            ):
                await finish(
                    db, interview, interview.engine_checkpoint.get("completion_reason", "covered")
                )
                await db.commit()
                finished = True
                reason = interview.end_reason
    if finished:
        await dispatch_jobs()
        await emit(
            iid,
            "session.completed",
            {
                "interview_id": iid,
                "end_reason": reason,
                "report_status": "generating",
                "message": "本次交流已结束，正在整理反馈。",
            },
        )


async def handle_control(iid: str, data: dict[str, Any], client_msg_id: str) -> None:
    action = data.get("action")
    media = action in (
        "playback_buffering",
        "playback_started",
        "playback_finished",
        "playback_skipped",
    )
    clarify = None
    close = False
    async with _locks[iid]:
        async with async_session() as db:
            interview = await repository.get_record(db, iid)
            if not interview or interview.status != "in_progress" or interview.deleted_at:
                raise AppError(409, "INVALID_STATE", "当前面试无法执行这个操作")
            cp = copy.deepcopy(interview.engine_checkpoint)
            if client_msg_id and client_msg_id in cp.get("control_receipts", {}):
                result = cp["control_receipts"][client_msg_id]
            else:
                if data.get("question_turn_id") != cp.get("current_turn_id"):
                    raise AppError(409, "VERSION_CONFLICT", "问题已更新，请同步后操作")
                if not media and data.get("session_version") != cp.get("session_version"):
                    raise AppError(409, "VERSION_CONFLICT", "会话状态已更新，请同步后操作")
                state = cp.get("turn_state")
                if media:
                    if state not in ("awaiting_answer", "thinking"):
                        return
                    playback_id = str(data.get("playback_id", ""))[:100]
                    if action == "playback_buffering":
                        cp.update(
                            playback_id=playback_id,
                            playback_state="buffering",
                            playback_at=utcnow().isoformat(),
                        )
                        block(interview, cp, "tts_buffering")
                    elif cp.get("playback_id") not in (None, playback_id):
                        return
                    elif action == "playback_started":
                        cp.update(
                            playback_id=playback_id,
                            playback_state="playing",
                            playback_at=utcnow().isoformat(),
                        )
                        unblock(interview, cp)
                    else:
                        cp["playback_state"] = "idle"
                        cp["awaiting_at"] = utcnow().isoformat()
                        unblock(interview, cp)
                        close = bool(cp.get("closing_after_reply"))
                elif action == "thinking":
                    if state not in ("awaiting_answer", "answering", "thinking"):
                        raise AppError(409, "INVALID_STATE", "请等待当前处理完成后再思考")
                    used = int(cp.get("thinking_requests", 0))
                    if used >= 2:
                        raise AppError(
                            409, "THINKING_LIMIT", "本题的思考时间已延长过一次，可继续回答"
                        )
                    cp.update(
                        thinking_requests=used + 1,
                        thinking_extensions=used,
                        thinking_until=(utcnow() + timedelta(seconds=30)).isoformat(),
                        turn_state="thinking",
                        playback_state="idle",
                    )
                    unblock(interview, cp)
                elif action == "continue":
                    if state != "thinking":
                        raise AppError(409, "INVALID_STATE", "当前不在思考阶段")
                    cp.update(
                        turn_state="answering"
                        if cp.get("attempt_status") == "active"
                        else "awaiting_answer",
                        thinking_until=None,
                    )
                    cp["awaiting_at"] = utcnow().isoformat()
                elif action in ("capture_closed", "retry_answer"):
                    if (
                        data.get("attempt_id") != cp.get("attempt_id")
                        or cp.get("attempt_status") != "active"
                    ):
                        raise AppError(409, "STALE_ATTEMPT", "请恢复当前作答后再提交")
                    if state not in (
                        "answering",
                        "thinking",
                        "finalizing_answer",
                        "recoverable_failure",
                    ):
                        raise AppError(409, "INVALID_STATE", "当前不能结束采集")
                    from datetime import datetime

                    if cp.get("answer_recovery_deadline") and utcnow() >= aware(
                        datetime.fromisoformat(cp["answer_recovery_deadline"])
                    ):
                        raise AppError(409, "ANSWER_RECOVERY_EXPIRED", "作答恢复时间已到")
                    if action == "retry_answer":
                        if state != "recoverable_failure":
                            raise AppError(409, "INVALID_STATE", "当前回答仍在处理中")
                        cp["retry_finalization_deadline"] = (
                            utcnow() + timedelta(seconds=20)
                        ).isoformat()
                    capture_closed(interview, cp)
                elif action == "clarify":
                    content = str(data.get("content", "")).strip()
                    if state not in ("awaiting_answer", "thinking") or not 1 <= len(content) <= 500:
                        raise AppError(
                            422, "VALIDATION_FAILED", "请在作答前说明需要澄清的范围（1–500 字）"
                        )
                    block(interview, cp, "clarification")
                    cp.update(turn_state="clarifying", clarification_request=content)
                    clarify = {
                        "question": cp.get("question_text", ""),
                        "request": content,
                        "jd_text": interview.input_snapshot.get("jd_text", ""),
                    }
                elif action == "task_working":
                    task = task_view(interview, cp)
                    if not task or task["state"] not in ("presented", "working"):
                        raise AppError(409, "INVALID_STATE", "当前没有可编辑的任务")
                    cp.setdefault("task_states", {}).setdefault(task["topic_id"], {})["state"] = (
                        "working"
                    )
                    unblock(interview, cp)
                else:
                    raise AppError(422, "VALIDATION_FAILED", "不支持的会话操作")
                if media:
                    interview.engine_checkpoint = cp
                else:
                    bump(interview, cp)
                result = {
                    **clock_snapshot(interview, cp),
                    "elapsed_ms": effective_elapsed(interview, cp),
                    "client_msg_id": client_msg_id,
                    "action": action,
                    "session_version": cp["session_version"],
                    "finalization_deadline": cp.get("finalization_deadline"),
                }
                receipts = dict(list(cp.get("control_receipts", {}).items())[-49:])
                if client_msg_id:
                    receipts[client_msg_id] = result
                cp["control_receipts"] = receipts
                interview.engine_checkpoint = cp
                await db.commit()
                version = interview.resource_version
                config = copy.deepcopy(interview.model_routes_snapshot["interviewer"])
    await emit(iid, "control.updated", result)
    if action == "capture_closed":
        await emit(iid, "answer.capture_closed", {**result, "attempt_id": data.get("attempt_id")})
    if not media:
        await emit(iid, "session.snapshot", await snapshot(iid))
    if clarify:
        started = monotonic()
        clarification_status = "success"
        gateway = Gateway()
        try:
            response = await gateway.text(config, "clarifier", clarify)
            response = response.strip()[:400]
            if not response:
                raise ValueError("empty clarification")
        except (AppError, ValueError):
            clarification_status = "failure"
            response = (
                "你可以先说明你采用的前提或范围，再围绕原问题作答；未给出的条件可以明确提出假设。"
            )
        async with _locks[iid]:
            async with async_session() as db:
                interview = await repository.get_record(db, iid)
                if (
                    not interview
                    or interview.status != "in_progress"
                    or interview.resource_version != version
                ):
                    return
                cp = copy.deepcopy(interview.engine_checkpoint)
                cp.setdefault("clarifications", []).append(
                    {
                        "question_turn_id": cp.get("current_turn_id"),
                        "request": cp.get("clarification_request"),
                        "response": response,
                        "at": utcnow().isoformat(),
                        "assistance": "scope_only",
                    }
                )
                cp.update(
                    turn_state="awaiting_answer",
                    clarification_text=response,
                    awaiting_at=utcnow().isoformat(),
                )
                cp["used_tokens"] = int(cp.get("used_tokens", 0)) + gateway.used_tokens
                interview.usage = {
                    **(interview.usage or {}),
                    "calls": (interview.usage or {}).get("calls", []) + gateway.calls,
                    "total_tokens": cp["used_tokens"],
                }
                unblock(interview, cp)
                bump(interview, cp)
                source = (
                    await repository.get_turn(db, cp.get("candidate_turn_id"))
                    if cp.get("candidate_turn_id")
                    else None
                )
                await record_event(
                    db,
                    iid,
                    "question_approval",
                    status="failure" if clarification_status == "failure" else "success",
                    duration_ms=int((monotonic() - started) * 1000),
                    attempt_id=source.attempt_id if source else None,
                    question_turn_id=cp.get("current_turn_id"),
                    response_kind="clarification",
                )
                await db.commit()
        await emit(iid, "session.snapshot", await snapshot(iid))
    if close:
        await finish_reply(iid)


async def submit_task(iid: str, topic_id: str, body: TaskInput, db: AsyncSession, user: User):
    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        previous = await repository.submission_for_client(db, iid, body.client_submission_id)
        if previous:
            if previous.topic_id != topic_id or any(
                getattr(previous, k) != getattr(body, k)
                for k in ("material_revision", "code", "explanation", "verification_plan")
            ):
                raise AppError(409, "CONTENT_CONFLICT", "这个提交标识已经用于不同内容")
            return TaskOutput(
                id=previous.id,
                revision=previous.revision,
                candidate_turn_id=previous.candidate_turn_id or "",
            )
        cp = copy.deepcopy(interview.engine_checkpoint)
        task = task_view(interview, cp)
        if (
            interview.status != "in_progress"
            or not task
            or task["topic_id"] != topic_id
            or (task["state"] not in ("presented", "working"))
        ):
            raise AppError(409, "INVALID_STATE", "当前任务已经提交或无法继续作答")
        if task["revision"] != body.material_revision:
            raise AppError(409, "VERSION_CONFLICT", "任务材料版本已更新，请恢复页面")
        seq = await repository.last_turn_seq(db, iid)
        submission = TaskSubmission(
            id=uuid7(), interview_id=iid, topic_id=topic_id, **body.model_dump(), revision=1
        )
        changed = changed_code_lines(body.code, str(task["material"].get("code", "")))
        changed_code = "\n".join(
            (f"{i}: {line}" for i, line in enumerate(body.code.splitlines(), 1) if i in changed)
        )
        content = "分析：" + body.explanation
        if changed_code:
            content += "\n候选人修改代码（未执行）：\n" + changed_code
        if body.verification_plan:
            content += "\n拟验证步骤（未执行）：\n" + body.verification_plan
        turn = InterviewTurn(
            id=uuid7(),
            interview_id=iid,
            seq=(seq or 0) + 1,
            role="candidate",
            topic_id=topic_id,
            question_turn_id=cp["current_turn_id"],
            kind="answer",
            content=content,
            input_mode="text",
            source="work_sample",
            asr_meta={
                "evidence_version": "revisions_v1",
                "artifact_id": submission.id,
                "revision": 1,
                "execution_status": "not_executed",
            },
        )
        submission.candidate_turn_id = turn.id
        repository.add_submission(db, submission, turn)
        if cp.get("attempt_id"):
            attempt = await repository.get_attempt(db, cp["attempt_id"])
            if attempt and attempt.status == "active":
                attempt.status = "cancelled"
        cp.setdefault("task_states", {})[topic_id] = {
            "state": "discussion",
            "submission": {
                "id": submission.id,
                "revision": 1,
                "code": body.code,
                "explanation": body.explanation,
                "verification_plan": body.verification_plan,
                "execution_status": "not_executed",
            },
        }
        block(interview, cp, "judge")
        cp.update(
            turn_state="judging",
            pending_action="judge",
            pending_answer_id=turn.id,
            candidate_turn_id=turn.id,
            attempt_status=None,
            attempt_id=None,
        )
        bump(interview, cp)
        await db.commit()
    await emit(iid, "session.snapshot", await snapshot(iid))
    schedule_advance(iid)
    return TaskOutput(id=submission.id, revision=1, candidate_turn_id=turn.id)


async def action_context(
    db: Any, interview: Interview, source: InterviewTurn
) -> list[dict[str, Any]]:
    rows = (await repository.previous_answers(db, interview.id, source.seq)).all()
    return [
        {
            "turn_id": t.id,
            "question_turn_id": t.question_turn_id,
            "revision": getattr(t, "revision", 1),
            "content": t.content,
        }
        for t in await effective_turns(db, list(reversed(rows)))
    ]


async def prepare_control(
    db: Any,
    interview: Interview,
    cp: dict[str, Any],
    source: InterviewTurn,
    proposal: dict[str, Any],
) -> str | None:
    """Runs inside the caller's transaction and returns an action requiring post-commit work."""
    try:
        action = checked_action(proposal, source.content)
    except (ValueError, TypeError):
        return None
    if action.action == "answer":
        return None
    source.kind = "control"
    source.judge = {"intent": "meta", "assessments": [], "control_action": action.action}
    cp.update(pending_action=None, attempt_id=None, attempt_status=None, pending_answer_id=None)
    if action.confidence >= 0.9 and action.action == "thinking":
        count = int(cp.get("thinking_requests", 0))
        cp.update(
            turn_state="thinking" if count < 2 else "awaiting_answer",
            thinking_requests=min(2, count + 1),
            thinking_extensions=min(1, count),
            thinking_until=(utcnow() + timedelta(seconds=30)).isoformat() if count < 2 else None,
        )
        if count >= 2:
            cp["clarification_text"] = "本题的思考时间已延长过一次，可以继续回答。"
        unblock(interview, cp)
        return "snapshot"
    if action.confidence >= 0.9 and action.action == "clarify":
        cp.update(turn_state="awaiting_answer", semantic_clarification=source.content[:500])
        unblock(interview, cp)
        return "clarify"
    candidates = await action_context(db, interview, source)
    target = next((t for t in candidates if t["turn_id"] == action.target_turn_id), None)
    label = {
        "thinking": "你希望先思考一下吗？",
        "clarify": "你希望澄清当前问题的范围吗？",
        "supplement": "请确认这段补充属于哪条回答。",
        "self_correction": "请确认要纠正的回答，原观点和纠正过程都会保留。",
        "transcription_correction": "请选择被误识别的回答，并核对更正后的完整文字。",
    }[action.action]
    cp["pending_control"] = {
        "id": uuid7(),
        "action": action.action,
        "source_turn_id": source.id,
        "target_turn_id": target["turn_id"] if target else None,
        "target_question_turn_id": target["question_turn_id"] if target else None,
        "base_revision": target["revision"] if target else None,
        "proposed_content": target["content"]
        if target and action.action == "transcription_correction"
        else source.content
        if action.action != "transcription_correction"
        else "",
        "confirmation_message": label,
        "candidates": candidates,
        "question_turn_id": cp.get("current_turn_id"),
    }
    cp["turn_state"] = "confirming_control"
    unblock(interview, cp)
    return "snapshot"


async def continue_clarification(iid: str) -> None:
    async with async_session() as db:
        interview = await repository.get_record(db, iid)
        if not interview or interview.status != "in_progress":
            return
        cp = interview.engine_checkpoint
        content = cp.get("semantic_clarification")
        if not content:
            return
        data = {
            "action": "clarify",
            "question_turn_id": cp.get("current_turn_id"),
            "session_version": cp["session_version"],
            "content": content,
        }
    await handle_control(iid, data, "semantic-clarify:" + str(cp.get("candidate_turn_id")))


async def resolve_control(
    iid: str, control_id: str, body: ResolveInput, defer: DeferredCall, db: AsyncSession, user: User
):
    request_hash = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    review = False
    clarify = False
    async with _locks[iid]:
        interview = await owned(db, iid, user.id)
        cp = copy.deepcopy(interview.engine_checkpoint)
        receipt = cp.get("semantic_receipts", {}).get(control_id)
        if receipt:
            if receipt["request_hash"] != request_hash:
                raise AppError(409, "CONTENT_CONFLICT", "这个确认已保存，不能重复改成不同内容")
            return receipt["result"]
        pending = cp.get("pending_control") or {}
        if (
            interview.status != "in_progress"
            or pending.get("id") != control_id
            or pending.get("question_turn_id") != cp.get("current_turn_id")
        ):
            raise AppError(409, "CONTROL_EXPIRED", "待确认内容已更新，请同步后操作")
        source = await repository.get_turn(db, pending["source_turn_id"])
        if not source or source.interview_id != iid:
            raise AppError(404, "NOT_FOUND", "原始话语不存在")
        turn_id, revision = (source.id, None)
        if body.decision == "as_answer":
            source.kind = "answer"
            source.asr_meta = {**(source.asr_meta or {}), "semantic_confirmed_answer": True}
            cp.update(turn_state="judging", pending_action="judge", pending_answer_id=source.id)
            from app.modules.interviews.domain.session_clock import block

            block(interview, cp, "judge")
        else:
            action = pending["action"]
            if action in ("supplement", "self_correction", "transcription_correction"):
                selected = body.target_turn_id or pending.get("target_turn_id")
                candidate = next(
                    (t for t in pending["candidates"] if t["turn_id"] == selected), None
                )
                target = await repository.get_turn(db, selected) if candidate else None
                if (
                    not candidate
                    or not target
                    or target.interview_id != iid
                    or (target.kind != "answer")
                ):
                    raise AppError(422, "TARGET_REQUIRED", "请选择要关联的原回答")
                effective = (await effective_turns(db, [target]))[0]
                if getattr(effective, "revision", 1) != candidate["revision"]:
                    raise AppError(409, "REVISION_CONFLICT", "原回答已有新的更正，请刷新后确认")
                content = (
                    body.content
                    if body.content is not None
                    else pending.get("proposed_content", "")
                ).strip()
                if not content:
                    raise AppError(422, "CONTENT_REQUIRED", "请填写核对后的内容")
                if action == "transcription_correction":
                    if target.source == "work_sample":
                        raise AppError(
                            422,
                            "ARTIFACT_REVISION_REQUIRED",
                            "代码任务提交保留原始版本，请使用补充或技术纠正说明变化",
                        )
                    if body.content is None:
                        raise AppError(422, "CONTENT_REQUIRED", "转写更正需要核对完整文字")
                    revision = candidate["revision"] + 1
                    repository.add_revision(
                        db,
                        AnswerRevision(
                            id=uuid7(),
                            turn_id=target.id,
                            revision=revision,
                            base_revision=candidate["revision"],
                            content=content,
                            reason="自然语言纠错，经用户核对",
                            source="user_correction",
                        ),
                    )
                    turn_id = target.id
                else:
                    seq = await repository.last_turn_seq(db, iid)
                    appended = InterviewTurn(
                        id=uuid7(),
                        interview_id=iid,
                        seq=(seq or 0) + 1,
                        role="candidate",
                        topic_id=target.topic_id,
                        question_turn_id=target.question_turn_id,
                        kind="answer",
                        content=content,
                        input_mode="text",
                        source=action,
                        asr_meta={
                            "addition_kind": action,
                            "evidence_version": "revisions_v1",
                            "source_turn_id": source.id,
                        },
                    )
                    repository.add_turn(db, appended)
                    turn_id = appended.id
                cp.update(pending_action=None, pending_answer_id=None, turn_state="awaiting_answer")
                cp["pending_control"] = None
                interview.engine_checkpoint = cp
                await db.flush()
                await invalidate_topic(db, interview, target.topic_id)
                cp = copy.deepcopy(interview.engine_checkpoint)
                cp["awaiting_at"] = utcnow().isoformat()
                review = True
            elif action == "thinking":
                count = int(cp.get("thinking_requests", 0))
                if count >= 2:
                    raise AppError(409, "THINKING_LIMIT", "本题思考已延长过一次")
                cp.update(
                    turn_state="thinking",
                    thinking_requests=count + 1,
                    thinking_extensions=count,
                    thinking_until=(utcnow() + timedelta(seconds=30)).isoformat(),
                )
            else:
                cp.update(
                    turn_state="awaiting_answer",
                    semantic_clarification=(body.content or source.content)[:500],
                )
                clarify = True
            unblock(interview, cp)
        cp["pending_control"] = None
        bump(interview, cp)
        result = {
            "control_id": control_id,
            "decision": body.decision,
            "session_version": cp["session_version"],
            "turn_id": turn_id,
            "revision": revision,
        }
        receipts = dict(list(cp.get("semantic_receipts", {}).items())[-49:])
        receipts[control_id] = {"request_hash": request_hash, "result": result}
        cp["semantic_receipts"] = receipts
        interview.engine_checkpoint = cp
        await db.commit()
    defer(emit, iid, "session.snapshot", await snapshot(iid))
    if review:
        defer(refresh_revised_evidence, iid)
    elif clarify:
        defer(continue_clarification, iid)
    elif body.decision == "as_answer":
        defer(schedule_advance, iid)
    return result


async def turn_completion(iid: str, body: CompletionInput, db: AsyncSession, user: User):
    """A provisional result, never evidence. Its transcript revision must still match at capture."""
    lock = _completion_locks.setdefault(iid, asyncio.Lock())
    if lock.locked():
        return CompletionOutput(decision="unknown", transcript_revision=body.transcript_revision)
    async with lock:
        interview = await owned(db, iid, user.id)
        if interview.input_snapshot.get("dialogue_version") != "semantic_v1":
            return CompletionOutput(
                decision="unknown", transcript_revision=body.transcript_revision
            )
        cp = copy.deepcopy(interview.engine_checkpoint)
        attempt = await repository.get_attempt(db, body.attempt_id)
        if (
            interview.status != "in_progress"
            or not attempt
            or attempt.interview_id != iid
            or (attempt.status != "active")
            or (cp.get("attempt_id") != attempt.id)
            or (body.question_turn_id != cp.get("current_turn_id"))
            or (body.session_version != cp.get("session_version"))
        ):
            raise AppError(409, "STALE_ATTEMPT", "请恢复当前回答后继续识别")
        fallback = CompletionOutput(
            decision="thinking" if cp.get("turn_state") == "thinking" else "unknown",
            transcript_revision=body.transcript_revision,
        )
        if cp.get("turn_state") != "answering":
            return fallback
        digest = hashlib.sha256(body.transcript.encode()).hexdigest()
        cached = cp.get("turn_completion", {})
        if cached.get("attempt_id") == body.attempt_id:
            if cached.get("digest") == digest:
                return CompletionOutput(
                    decision=cached["decision"], transcript_revision=body.transcript_revision
                )
            if body.transcript_revision <= cached.get("transcript_revision", 0):
                return fallback
            from app.modules.interviews.domain.session_clock import elapsed_since

            if elapsed_since(cached.get("at")) < 1500:
                return fallback
        version = interview.resource_version
        gateway = Gateway()
        started = monotonic()
        status: Literal["success", "failure", "cancelled", "timeout"] = "success"
        try:
            raw = await gateway.json(
                interview.model_routes_snapshot["judge"],
                "turn_completion",
                {"question": cp.get("question_text", ""), "transcript": body.transcript},
                max_attempts=1,
            )
            decision = TurnCompletion.model_validate(raw)
            result = decision.decision if decision.confidence >= 0.85 else "unknown"
        except asyncio.CancelledError:
            await db.rollback()

            async def settle_cancelled() -> None:
                async with _locks[iid]:
                    async with async_session() as cancelled_db:
                        current = await repository.get_record(cancelled_db, iid)
                        if not current or current.deleted_at or current.status != "in_progress":
                            return
                        saved = copy.deepcopy(current.engine_checkpoint)
                        saved["used_tokens"] = (
                            int(saved.get("used_tokens", 0)) + gateway.used_tokens
                        )
                        current.engine_checkpoint = saved
                        current.usage = {
                            **(current.usage or {}),
                            "calls": (current.usage or {}).get("calls", []) + gateway.calls,
                            "total_tokens": saved["used_tokens"],
                        }
                        await record_event(
                            cancelled_db,
                            iid,
                            "end_detection",
                            status="cancelled",
                            duration_ms=int((monotonic() - started) * 1000),
                            attempt_id=body.attempt_id,
                            question_turn_id=body.question_turn_id,
                        )
                        await cancelled_db.commit()

            await asyncio.shield(settle_cancelled())
            raise
        except (AppError, ValueError, TypeError) as exc:
            result = "unknown"
            status = (
                "timeout"
                if isinstance(exc, AppError) and exc.code == "MODEL_TIMEOUT"
                else "failure"
            )
        async with _locks[iid]:
            await repository.refresh_record(db, interview)
            if interview.deleted_at or interview.status != "in_progress":
                return fallback
            await repository.refresh_attempt(db, attempt)
            cp = copy.deepcopy(interview.engine_checkpoint)
            cp["used_tokens"] = int(cp.get("used_tokens", 0)) + gateway.used_tokens
            interview.usage = {
                **(interview.usage or {}),
                "calls": (interview.usage or {}).get("calls", []) + gateway.calls,
                "total_tokens": cp["used_tokens"],
            }
            if (
                attempt.status != "active"
                or attempt.question_turn_id != body.question_turn_id
                or interview.resource_version != version
                or (cp.get("attempt_id") != body.attempt_id)
                or (cp.get("turn_state") != "answering")
            ):
                result = "unknown"
            else:
                cp["turn_completion"] = {
                    "attempt_id": body.attempt_id,
                    "transcript_revision": body.transcript_revision,
                    "digest": digest,
                    "decision": result,
                    "at": utcnow().isoformat(),
                }
            interview.engine_checkpoint = cp
            await record_event(
                db,
                iid,
                "end_detection",
                status=status,
                duration_ms=int((monotonic() - started) * 1000),
                attempt_id=body.attempt_id,
                question_turn_id=body.question_turn_id,
            )
            await db.commit()
        return CompletionOutput(decision=result, transcript_revision=body.transcript_revision)


async def get_record(db: AsyncSession, iid: str) -> Interview | None:
    return await repository.get_record(db, iid)


async def get_turn(db: AsyncSession, turn_id: str) -> InterviewTurn | None:
    return await repository.get_turn(db, turn_id)


async def refresh_record(db: AsyncSession, interview: Interview) -> None:
    await repository.refresh_record(db, interview)


def set_model_routes(interview: Interview, routes: dict[str, Any]) -> None:
    interview.model_routes_snapshot = routes


async def turns_for_report(db: AsyncSession, iid: str) -> list[InterviewTurn]:
    return list((await repository.ordered_turns(db, iid)).all())


async def submissions_for_report(db: AsyncSession, iid: str) -> list[TaskSubmission]:
    return await repository.submissions_for_report(db, iid)


async def history_for_report(db: AsyncSession, user_id: str) -> list[Interview]:
    return list(await repository.history_for_user(db, user_id))


async def update_report_prompt_version(
    db: AsyncSession, iid: str, resource_version: int, prompt_versions: dict[str, Any]
) -> bool:
    return await repository.update_report_prompt_version(db, iid, resource_version, prompt_versions)


async def save_report_usage(
    db: AsyncSession, iid: str, resource_version: int, usage: dict[str, Any]
) -> None:
    await repository.save_report_usage(db, iid, resource_version, usage)


async def validate_outline_job(db: AsyncSession, iid: str, version: int) -> bool:
    row = await repository.get_record(db, iid)
    return bool(
        row
        and row.deleted_at is None
        and (row.status == "preparing")
        and (row.resource_version == version)
    )


async def execute_outline_job(iid: str, version: int, payload: dict[str, Any]) -> None:
    await prepare_interview(iid, version)


async def fail_outline_job(db: AsyncSession, iid: str, version: int) -> None:
    await repository.fail_outline(db, iid, version)


async def model_config_in_use(db: AsyncSession, config_id: str) -> bool:
    return any(
        isinstance(route, dict) and route.get("id") == config_id
        for interview in await repository.active_model_snapshots(db)
        for route in (interview.model_routes_snapshot or {}).values()
    )


session_locks = _locks
