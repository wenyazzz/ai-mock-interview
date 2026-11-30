"""Evidence, artifact and expression analysis used by report generation."""

import re
import statistics
from collections.abc import Sequence
from typing import Any

from app.core.security import aware
from app.modules.interviews.service import (
    InterviewTurn,
    TaskSubmission,
    changed_code_lines,
    grounded_rewrite,
)


def validate_evaluation(
    result: dict[str, Any], topic: dict[str, Any], answers: list[InterviewTurn]
) -> tuple[list[dict[str, Any]], bool]:
    """No evidence may cross candidate, question or topic boundaries."""
    by_id = {a.id: a for a in answers}
    entries = result.get("assessments", [])
    if not isinstance(entries, list):
        return ([], False)
    valid = []
    malformed = False
    for entry in entries:
        if not isinstance(entry, dict):
            malformed = True
            continue
        if entry.get("evidence_status") == "insufficient":
            continue
        turn = by_id.get(str(entry.get("turn_id", "")))
        quote = entry.get("quote")
        score = entry.get("score")
        reason = entry.get("reason")
        if (
            not turn
            or turn.role != "candidate"
            or turn.kind == "meta"
            or (entry.get("point_id") not in topic["assessment_point_ids"])
            or (not isinstance(quote, str))
            or (not quote.strip())
            or (quote not in turn.content)
            or (
                (
                    getattr(turn, "evidence_version_required", False)
                    or entry.get("revision") is not None
                )
                and entry.get("revision") != getattr(turn, "revision", 1)
            )
            or (not isinstance(reason, str))
            or (not reason.strip())
            or isinstance(score, bool)
            or (not isinstance(score, (int, float)))
            or (not 0 <= score <= 100)
        ):
            malformed = True
            continue
        valid.append({**entry, "revision": getattr(turn, "revision", 1)})
    return (valid, not malformed)


def faithful_rewrite(result: dict[str, Any], answers: list[InterviewTurn]) -> str:
    return str(grounded_rewrite(result, answers)["text"])


def public_artifact(submission: TaskSubmission, material_code: str = "") -> dict[str, Any]:
    return {
        "artifact_id": submission.id,
        "revision": submission.revision,
        "material_revision": submission.material_revision,
        "code": submission.code,
        "explanation": submission.explanation,
        "verification_plan": submission.verification_plan,
        "candidate_turn_id": submission.candidate_turn_id,
        "candidate_changed_lines": sorted(changed_code_lines(submission.code, material_code)),
        "execution_status": "not_executed",
        "created_at": aware(submission.created_at).isoformat(),
    }


def validate_artifact_evidence(
    result: dict[str, Any], submissions: list[TaskSubmission], material_code: str = ""
) -> list[dict[str, Any]]:
    by_id = {submission.id: submission for submission in submissions}
    valid = []
    for entry in (
        result.get("artifact_evidence", [])
        if isinstance(result.get("artifact_evidence"), list)
        else []
    ):
        if not isinstance(entry, dict):
            continue
        submission = by_id.get(str(entry.get("artifact_id", "")))
        locator = entry.get("locator", {})
        if (
            not submission
            or entry.get("revision") != submission.revision
            or (not isinstance(locator, dict))
        ):
            continue
        start, end = (locator.get("line_start"), locator.get("line_end"))
        lines = submission.code.splitlines()
        quote = entry.get("quote")
        changed = changed_code_lines(submission.code, material_code)
        if (
            isinstance(start, int)
            and (not isinstance(start, bool))
            and isinstance(end, int)
            and (1 <= start <= end <= len(lines))
            and (set(range(start, end + 1)) <= changed)
            and isinstance(quote, str)
            and quote.strip()
            and (quote in "\n".join(lines[start - 1 : end]))
        ):
            valid.append(
                {
                    "artifact_id": submission.id,
                    "revision": submission.revision,
                    "locator": {"line_start": start, "line_end": end},
                    "quote": quote,
                }
            )
    return valid


def focused_outcome(
    result: dict[str, Any], answers: list[InterviewTurn], criteria: list[str]
) -> dict[str, Any]:
    """A success label needs a supported judgement for every declared practice criterion."""
    by_id = {
        answer.id: answer
        for answer in answers
        if answer.role == "candidate" and answer.kind == "answer"
    }
    checked = {
        criterion: {
            "criterion": criterion,
            "status": "unknown",
            "turn_id": None,
            "revision": None,
            "quote": "",
        }
        for criterion in criteria
    }
    for entry in (
        result.get("practice_assessments", [])
        if isinstance(result.get("practice_assessments"), list)
        else []
    ):
        if not isinstance(entry, dict) or entry.get("criterion") not in criteria:
            continue
        answer = by_id.get(str(entry.get("turn_id", "")))
        quote = entry.get("quote")
        if (
            not answer
            or entry.get("revision") != getattr(answer, "revision", 1)
            or (not isinstance(quote, str))
            or (not quote.strip())
            or (quote not in answer.content)
            or (entry.get("status") not in ("met", "not_met"))
        ):
            continue
        checked[entry["criterion"]] = {
            key: entry[key] for key in ("criterion", "status", "turn_id", "revision", "quote")
        }
    statuses = {criterion: entry["status"] for criterion, entry in checked.items()}
    outcome = "insufficient_evidence"
    if criteria and all(statuses.get(criterion) == "met" for criterion in criteria):
        outcome = "achieved"
    elif any(status == "not_met" for status in statuses.values()):
        outcome = "needs_practice"
    return {"outcome": outcome, "assessments": list(checked.values())}


def speech_metrics(turns: Sequence[InterviewTurn]) -> dict[str, Any] | None:
    voices = [
        t for t in turns if t.role == "candidate" and t.input_mode == "voice" and (t.kind != "meta")
    ]
    if not voices:
        return None
    durations = [(t.audio_ms or (t.asr_meta or {}).get("duration_ms") or 0) / 1000 for t in voices]
    valid = [d for d in durations if d > 0]
    total_seconds = sum(valid)
    words = sum(
        (
            len(t.content.replace(" ", ""))
            for t, duration in zip(voices, durations, strict=True)
            if duration > 0
        )
    )
    fillers = []
    for turn in voices:
        for match in re.finditer("嗯+|那个|就是", turn.content):
            fillers.append(
                {
                    "turn_id": turn.id,
                    "word": match.group(),
                    "quote": turn.content[max(0, match.start() - 10) : match.end() + 10],
                }
            )
    return {
        "available": bool(valid),
        "unavailable_reason": None if valid else "本场没有可靠的作答时长，无法计算语速。",
        "speed_basis": "answer_total",
        "speed_basis_label": "按作答总时长计算（包含停顿）",
        "words_per_minute": round(words / total_seconds * 60, 1) if total_seconds else None,
        "filler_count": len(fillers),
        "fillers": fillers[:20],
        "average_answer_seconds": round(statistics.mean(valid), 1) if valid else None,
        "longest_answer_seconds": round(max(valid), 1) if valid else None,
        "duration_distribution": [
            {"turn_id": t.id, "seconds": d} for t, d in zip(voices, durations, strict=True)
        ],
    }


def string_items(result: dict[str, Any], name: str) -> list[str]:
    values = result.get(name, [])
    return [s[:1000] for s in values if isinstance(s, str)][:8] if isinstance(values, list) else []
