"""A persisted clock: overlapping blocking work is one interval, never double counted."""

from datetime import datetime
from typing import Any

from app.core.security import aware, utcnow


def elapsed_since(value: str | None) -> int:
    return (
        max(0, int((utcnow() - aware(datetime.fromisoformat(value))).total_seconds() * 1000))
        if value
        else 0
    )


def running(interview: Any, cp: dict[str, Any]) -> bool:
    return (
        interview.status == "in_progress"
        and cp.get("turn_state") != "waiting_model"
        and not cp.get("blocked_at")
    )


def effective_elapsed(interview: Any, cp: dict[str, Any] | None = None) -> int:
    cp = cp if cp is not None else interview.engine_checkpoint
    return int(cp.get("elapsed_ms", 0)) + (
        elapsed_since(cp.get("clock_at")) if running(interview, cp) else 0
    )


def tick(interview: Any, cp: dict[str, Any]) -> None:
    cp["elapsed_ms"] = effective_elapsed(interview, cp)
    cp["clock_at"] = utcnow().isoformat() if running(interview, cp) else None


def block(interview: Any, cp: dict[str, Any], reason: str) -> None:
    tick(interview, cp)
    if not cp.get("blocked_at"):
        cp["blocked_at"] = utcnow().isoformat()
    cp["blocking_reason"] = reason
    cp["clock_at"] = None


def unblock(interview: Any, cp: dict[str, Any]) -> None:
    cp["system_wait_ms"] = int(cp.get("system_wait_ms", 0)) + elapsed_since(cp.get("blocked_at"))
    cp["blocked_at"] = None
    cp["blocking_reason"] = None
    cp["clock_at"] = utcnow().isoformat() if interview.status == "in_progress" else None


def clock_snapshot(interview: Any, cp: dict[str, Any]) -> dict[str, Any]:
    end = interview.ended_at or utcnow()
    wall = (
        max(0, int((aware(end) - aware(interview.started_at)).total_seconds() * 1000))
        if interview.started_at
        else 0
    )
    return {
        "clock_running": running(interview, cp),
        "system_wait_ms": int(cp.get("system_wait_ms", 0)) + elapsed_since(cp.get("blocked_at")),
        "wall_elapsed_ms": wall,
        "blocking_reason": cp.get("blocking_reason"),
    }
