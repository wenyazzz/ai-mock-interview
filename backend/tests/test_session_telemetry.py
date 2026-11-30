"""Timing events deduplicate, stay private and never bridge independent clocks."""

import pytest
from sqlalchemy import select

from app.core.deps import current_user
from app.core.security import uuid7
from app.main import app
from app.model_registry import AnswerAttempt, Interview, InterviewTurn, TelemetryEvent, User
from app.modules.interviews.service import summarize_events


def timing(identifier, stage, when, **kwargs):
    return TelemetryEvent(
        id=identifier,
        event_id=identifier,
        interview_id="i",
        stage=stage,
        status=kwargs.pop("status", "success"),
        clock_source=kwargs.pop("clock_source", "browser"),
        page_session_id=kwargs.pop("page_session_id", "page-a"),
        attempt_id=kwargs.pop("attempt_id", "answer-a"),
        client_monotonic_ms=when,
        response_kind=kwargs.pop("response_kind", "normal_question"),
        **kwargs,
    )


def test_interval_pairing_keeps_failures_and_does_not_cross_page_or_clock():
    events = [
        timing("speech", "speech_end", 1000),
        timing("confirmed", "end_confirmed", 2000),
        timing("reply", "response_started", 4500),
        timing("direct", "end_detection", 2000, duration_ms=1000),
        timing("failure", "end_detection", 1900, duration_ms=900, status="failure"),
        timing("new-page", "response_started", 2400, page_session_id="page-b"),
        timing("server", "response_started", None, clock_source="server", page_session_id=None),
        timing("clarify", "end_confirmed", 3000, response_kind="clarification"),
        timing("clarify-reply", "response_started", 3600, response_kind="clarification"),
    ]
    data = summarize_events(events)
    groups = {
        (row["stage"], row["clock_source"], row["response_kind"]): row for row in data["stages"]
    }
    detection = groups["end_detection", "browser", "normal_question"]
    assert detection["sample_count"] == 1 and detection["status_counts"] == {
        "success": 1,
        "failure": 1,
    }
    assert detection["p90_ms"] == 1000
    assert groups["response_delay", "browser", "normal_question"]["p50_ms"] == 2500
    assert groups["response_delay", "browser", "clarification"]["p50_ms"] == 600
    assert data["unpaired_events"] == 1


@pytest.mark.asyncio
async def test_telemetry_api_deduplicates_rejects_content_and_checks_ownership(client, db, admin):
    interview = Interview(id=uuid7(), user_id=admin["id"], status="completed")
    db.add(interview)
    await db.flush()
    question = InterviewTurn(
        id=uuid7(),
        interview_id=interview.id,
        seq=1,
        role="interviewer",
        kind="question",
        content="不会进入计时数据的正文",
    )
    db.add(question)
    await db.flush()
    attempt = AnswerAttempt(
        id=uuid7(),
        interview_id=interview.id,
        question_turn_id=question.id,
        session_version=1,
        mode="voice",
        status="committed",
    )
    db.add(attempt)
    await db.commit()
    endpoint = f"/api/v1/interviews/{interview.id}/telemetry"
    event = {
        "event_id": "sample-1",
        "stage": "asr",
        "status": "success",
        "page_session_id": "page-1",
        "client_monotonic_ms": 5000,
        "duration_ms": 1200,
        "attempt_id": attempt.id,
        "question_turn_id": question.id,
    }
    first = await client.post(endpoint, json={"events": [event, event]})
    assert first.status_code == 200, first.text
    assert first.json() == {"accepted": 1, "duplicates": 1, "dropped": 0}
    assert (await client.post(endpoint, json={"events": [event]})).json()["duplicates"] == 1
    assert (
        await client.post(endpoint, json={"events": [{**event, "duration_ms": 1300}]})
    ).status_code == 409
    assert (
        await client.post(endpoint, json={"events": [{**event, "text": "禁止正文"}]})
    ).status_code == 422
    metrics = await client.get(endpoint + "/metrics")
    assert metrics.status_code == 200 and "正文" not in metrics.text
    assert metrics.json()["stages"][0]["p50_ms"] == 1200
    assert len((await db.scalars(select(TelemetryEvent))).all()) == 1
    other = User(id=uuid7(), username="timing_other", nickname="另一位", password_hash="unused")
    db.add(other)
    await db.commit()
    app.dependency_overrides[current_user] = lambda: other
    try:
        assert (await client.get(endpoint + "/metrics")).status_code == 404
    finally:
        app.dependency_overrides.pop(current_user, None)
