"""Public views of interviews and submitted evidence; no database writes."""

from __future__ import annotations

from typing import Any

from pydantic import TypeAdapter

from app.core.security import aware

from . import ports
from .domain.rules import LABELS, completion_check
from .domain.session_clock import effective_elapsed
from .models import AnswerRevision, Interview, InterviewTurn


def public_turn(turn: InterviewTurn) -> dict[str, Any]:
    result = {
        k: getattr(turn, k)
        for k in (
            "id",
            "seq",
            "role",
            "topic_id",
            "question_turn_id",
            "attempt_id",
            "kind",
            "content",
            "input_mode",
            "source",
            "audio_ms",
            "created_at",
            "interrupted",
            "supersedes_turn_id",
        )
    }
    for date_key in ("created_at",):
        if result.get(date_key):
            result[date_key] = aware(result[date_key]).isoformat()
    result["audio_url"] = (
        f"/api/v1/interviews/{turn.interview_id}/turns/{turn.id}/audio" if turn.audio_key else None
    )
    result["revision"] = getattr(turn, "revision", 1)
    result["original_content"] = getattr(turn, "original_content", turn.content)
    return result


def public_interview(
    interview: Interview, report: ports.ReportView | None = None
) -> dict[str, Any]:
    snapshot = interview.input_snapshot or {}
    result = {
        k: getattr(interview, k)
        for k in (
            "id",
            "status",
            "resource_version",
            "job_target_id",
            "resume_id",
            "recruitment_stage",
            "type",
            "duration_min",
            "difficulty",
            "persona",
            "answer_mode",
            "voice",
            "created_at",
            "started_at",
            "ended_at",
            "end_reason",
            "error_message",
        )
    }
    for date_key in ("created_at", "started_at", "ended_at"):
        if result.get(date_key):
            result[date_key] = aware(result[date_key]).isoformat()
    result.update(
        session_kind=snapshot.get("session_kind", "interview"),
        knowledge_base_ids=[
            kb["id"] for kb in snapshot.get("knowledge_snapshot", {}).get("knowledge_bases", [])
        ],
        knowledge_base_names=[
            kb["name"] for kb in snapshot.get("knowledge_snapshot", {}).get("knowledge_bases", [])
        ],
        use_question_bank=bool(snapshot.get("use_question_bank")),
        experience_mode=snapshot.get("experience_mode", "practice"),
        capability_plan=snapshot.get("capability_snapshot", {}).get("capabilities", []),
        position_name=snapshot.get("title", "目标岗位"),
        position_category=snapshot.get("category", "其他"),
        company=snapshot.get("company", ""),
        resume_name=snapshot.get("resume_name"),
        elapsed_ms=effective_elapsed(interview),
        models={
            k: v.get("model")
            for k, v in (interview.model_routes_snapshot or {}).items()
            if k in ("planner", "judge", "interviewer", "reporter")
        },
        coverage_summary=coverage_summary(interview),
        report_status=report.status if report else None,
        report_scope=report.report_scope if report else None,
        overall_score=report.overall_score if report else None,
        grade=report.grade if report else None,
    )
    return result


def coverage_summary(interview: Interview) -> dict[str, Any]:
    plan = interview.outline or {}
    progress = (interview.engine_checkpoint or {}).get("progress")
    if not plan or not progress:
        return {"assessed_topics": 0, "planned_min_topics": 0, "ratio": 0, "dimensions": []}
    check = completion_check(plan, progress)
    dimension_status = []
    for dimension in plan["assessment_plan"]["required_dimensions"]:
        points = [
            p
            for p in plan["assessment_plan"]["points"]
            if p["dimension"] == dimension and p.get("required")
        ]
        states = [progress["points"][p["id"]]["status"] for p in points]
        status = (
            "covered"
            if all(s == "sufficient" for s in states)
            else "not_asked"
            if all(s == "not_asked" for s in states)
            else "in_progress"
        )
        dimension_status.append({"key": dimension, "label": LABELS[dimension], "status": status})
    return {
        "assessed_topics": check["assessable_topic_count"],
        "planned_min_topics": check["min_topic_count"],
        "ratio": check["ratio"],
        "dimensions": dimension_status,
        "required_depth_satisfied": check["required_depth_satisfied"],
    }


def revision_output(revision: AnswerRevision, version: int | None = None) -> dict[str, Any]:
    return {
        "turn_id": revision.turn_id,
        "revision": revision.revision,
        "base_revision": revision.base_revision,
        "content": revision.content,
        "reason": revision.reason,
        "source": revision.source,
        "created_at": aware(revision.created_at).isoformat(),
        "session_version": version,
    }


def json_serializable(data: dict[str, Any]) -> dict[str, Any]:
    return TypeAdapter(dict[str, Any]).dump_python(data, mode="json")


def task_view(interview: Interview, cp: dict[str, Any]) -> dict[str, Any] | None:
    topic = next(
        (
            t
            for t in (interview.outline or {}).get("topics", [])
            if t["id"] == cp.get("pending_topic_id")
        ),
        None,
    )
    if (
        not topic
        or not topic.get("task")
        or (not cp.get("current_turn_id"))
        or (not cp.get("progress", {}).get("topics", {}).get(topic["id"], {}).get("asked"))
        or (cp.get("turn_state") == "waiting_model")
    ):
        return None
    material = {
        k: v
        for k, v in topic["task"].items()
        if k
        in {
            "id",
            "version",
            "title",
            "language",
            "code",
            "context",
            "input_conditions",
            "constraints",
            "question",
            "budget_sec",
        }
    }
    saved = cp.get("task_states", {}).get(topic["id"], {})
    return {
        "topic_id": topic["id"],
        "material": material,
        "revision": str(material.get("version", "task_v1")),
        "state": saved.get("state", "presented"),
        "submission": saved.get("submission"),
        "remaining_sec": max(
            0,
            int(topic["task"].get("budget_sec", topic["time_budget_sec"]))
            - (
                effective_elapsed(interview, cp)
                - int(
                    cp.get("progress", {})
                    .get("topics", {})
                    .get(topic["id"], {})
                    .get("started_elapsed_ms")
                    or 0
                )
            )
            // 1000,
        ),
    }
