"""Keep model request context distinct from the complete server-side evidence history."""

from __future__ import annotations

import copy
from typing import Any


def compact_interviewer_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove duplicate conversation copies without truncating attributed statements."""
    compacted = copy.deepcopy({key: value for key, value in payload.items() if key != "memory_history"})
    # Full memory_history is consumed by project_memory on the server. The request
    # retains its derived facts, this topic, recent turns, and all cited sources.
    history_fields = ("topic_history", "recent_history", "history")
    latest: dict[str, dict[str, Any]] = {}
    for field in history_fields:
        for turn in compacted.get(field, []):
            identifier = turn.get("id") or turn.get("turn_id")
            if identifier and (
                identifier not in latest
                or turn.get("revision", 1) > latest[identifier].get("revision", 1)
            ):
                latest[identifier] = turn
    seen: set[str] = set()
    for field in history_fields:
        if field not in compacted:
            continue
        unique = []
        for turn in compacted[field]:
            identifier = turn.get("id") or turn.get("turn_id")
            if not identifier:
                unique.append(turn)
            elif identifier not in seen:
                unique.append(latest[identifier])
                seen.add(identifier)
        compacted[field] = unique
    task = (compacted.get("topic") or {}).get("task")
    if isinstance(task, dict):
        task.pop("reference_analysis", None)
    return compacted
