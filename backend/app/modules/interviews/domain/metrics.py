"""Timing aggregation within a single clock domain."""

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import Any

from ..models import TelemetryEvent
from ..schemas import MAX_INTERVAL_MS, MetricsOutput, StageMetrics


def percentile(values: list[float], ratio: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * ratio
    lower = math.floor(position)
    upper = math.ceil(position)
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower), 1)


def summarize_events(events: Sequence[TelemetryEvent]) -> dict[str, Any]:
    """Failures count even without duration; a reconnect never fabricates an interval."""
    groups: dict[tuple[str, str, str], list[tuple[str, float | None]]] = defaultdict(list)
    attempts: dict[tuple[str, str, str], list[TelemetryEvent]] = defaultdict(list)
    paired = 0
    paired_event_ids: set[str] = set()
    interval_stages = {"speech_end", "end_confirmed", "response_started"}
    for event in events:
        kind = event.response_kind or "normal_question"
        groups[event.stage, event.clock_source, kind].append((event.status, event.duration_ms))
        if (
            event.clock_source == "browser"
            and event.page_session_id
            and event.attempt_id
            and (event.client_monotonic_ms is not None)
            and (event.stage in interval_stages)
        ):
            attempts[event.page_session_id, event.attempt_id, kind].append(event)
    for related in attempts.values():
        confirmed = sorted(
            (
                event
                for event in related
                if event.stage == "end_confirmed" and event.status == "success"
            ),
            key=lambda event: event.client_monotonic_ms or 0,
        )
        if not confirmed:
            continue
        confirm = confirmed[0]
        confirm_ms = confirm.client_monotonic_ms or 0
        speech = [
            event
            for event in related
            if event.stage == "speech_end"
            and event.status == "success"
            and ((event.client_monotonic_ms or 0) <= confirm_ms)
        ]
        response = [
            event
            for event in related
            if event.stage == "response_started" and (event.client_monotonic_ms or 0) >= confirm_ms
        ]
        for stage, end, start in (
            (
                "end_detection",
                confirm,
                max(speech, key=lambda event: event.client_monotonic_ms or 0) if speech else None,
            ),
            (
                "response_delay",
                min(response, key=lambda event: event.client_monotonic_ms or 0)
                if response
                else None,
                confirm,
            ),
        ):
            if not start or not end:
                continue
            duration = (end.client_monotonic_ms or 0) - (start.client_monotonic_ms or 0)
            if not 0 <= duration <= MAX_INTERVAL_MS:
                continue
            kind = start.response_kind or "normal_question"
            direct = [
                event
                for event in events
                if event.clock_source == "browser"
                and event.stage == stage
                and (event.status == "success")
                and (event.attempt_id == start.attempt_id)
                and (event.page_session_id == start.page_session_id)
                and ((event.response_kind or "normal_question") == kind)
            ]
            for event in direct:
                groups[stage, "browser", kind].remove((event.status, event.duration_ms))
            groups[stage, "browser", kind].append(
                (end.status, duration if end.status == "success" else None)
            )
            paired += 1
            paired_event_ids.update((start.id, end.id))
    stages: list[StageMetrics] = []
    for (stage, source, kind), rows in sorted(groups.items()):
        if not rows:
            continue
        durations = [
            duration for status, duration in rows if status == "success" and duration is not None
        ]
        stages.append(
            StageMetrics.model_validate(
                {
                    "stage": stage,
                    "clock_source": source,
                    "response_kind": kind,
                    "event_count": len(rows),
                    "sample_count": len(durations),
                    "missing_duration_count": sum((duration is None for _, duration in rows)),
                    "status_counts": dict(Counter((status for status, _ in rows))),
                    "p50_ms": percentile(durations, 0.5),
                    "p90_ms": percentile(durations, 0.9),
                    "p95_ms": percentile(durations, 0.95),
                }
            )
        )
    return MetricsOutput(
        total_events=len(events),
        stages=stages,
        paired_intervals=paired,
        unpaired_events=sum(
            event.stage in interval_stages
            and event.clock_source == "browser"
            and (event.id not in paired_event_ids)
            for event in events
        ),
    ).model_dump()
