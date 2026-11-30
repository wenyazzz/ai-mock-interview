"""Regression: an unanswered opening must publish a new question that accepts text."""

import asyncio
import copy
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_interview_flow import client as flow_client
from test_interview_flow import create_ready

from app.core.database import async_session
from app.core.security import utcnow
from app.model_registry import Interview, InterviewTurn, TelemetryEvent, User
from app.modules.interviews import service as interviews

client = flow_client


def test_unanswered_opening_timeout_publishes_answerable_question(client, monkeypatch):
    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)
    scheduled = []
    # Execute the scheduled work explicitly so a publish exception reaches pytest.
    # Generation, validation, persistence and telemetry all use their real mock paths.
    monkeypatch.setattr(interviews, "schedule_advance", scheduled.append)

    async def timeout_and_advance():
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            cp = copy.deepcopy(interview.engine_checkpoint)
            opening_id = cp["current_turn_id"]
            cp["awaiting_at"] = (utcnow() - timedelta(seconds=121)).isoformat()
            interview.engine_checkpoint = cp
            await db.commit()
        await interviews.check_session_boundary(iid)
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            timeout = await db.get(InterviewTurn, interview.engine_checkpoint["pending_answer_id"])
            assert timeout.kind == "no_input"
            assert timeout.attempt_id is None
        await interviews.advance(iid)
        state = await interviews.snapshot(iid)
        assert state["turn_state"] == "awaiting_answer", state["turn_state"]
        assert state["current_turn_id"] != opening_id
        assert state["attempt_id"] is None and state["attempt_status"] is None
        assert state["pending_action"] is None
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            assert state["current_turn_id"] in interview.engine_checkpoint["approved_turn_ids"]
            approval = await db.scalar(select(TelemetryEvent).where(TelemetryEvent.interview_id == iid, TelemetryEvent.stage == "question_approval"))
            assert approval and approval.attempt_id is None and approval.status == "success"
        attempt_id = str(uuid.uuid4())
        started = await interviews.begin_answer(iid, {"question_turn_id": state["current_turn_id"], "attempt_id": attempt_id, "session_version": state["session_version"], "mode": "text"}, str(uuid.uuid4()))
        answer = {"question_turn_id": state["current_turn_id"], "attempt_id": attempt_id, "session_version": started["session_version"], "source": "typed", "text": "合成测试：我负责课程项目接口，并测试了错误输入。"}
        receipt, fresh = await interviews.submit_answer(iid, answer, str(uuid.uuid4()))
        assert fresh and receipt["candidate_turn_id"]

    client.portal.call(timeout_and_advance)
    assert scheduled == [iid]


def test_telemetry_followup_migration_repairs_applied_schema_and_preserves_records(
    tmp_path, postgres_database
):
    backend = Path(__file__).resolve().parents[1]

    def migrate(database_url, folder, *arguments):
        folder.mkdir(exist_ok=True)
        environment = {
            **os.environ,
            "DATA_DIR": str(folder),
            "DATABASE_URL": database_url,
            "MOCK_LLM": "true",
            "TASK_BACKEND": "disabled",
        }
        completed = subprocess.run(
            [sys.executable, "-m", "alembic", *arguments],
            cwd=backend, env=environment, capture_output=True, text=True, timeout=30,
        )
        assert completed.returncode == 0, completed.stderr

    async def inspect_database(database_url, *, seed_legacy=False, assert_records=False):
        migration_engine = create_async_engine(database_url, poolclass=NullPool)
        try:
            async with migration_engine.begin() as connection:
                if seed_legacy:
                    # Reproduce an already applied d16 schema before response_kind existed.
                    await connection.execute(text("ALTER TABLE telemetry_events DROP COLUMN response_kind"))
                    await connection.execute(User.__table__.insert().values(
                        id="synthetic-user", username="migration-test-user",
                        password_hash="unused-synthetic-hash", nickname="合成用户",
                    ))
                    await connection.execute(Interview.__table__.insert().values(
                        id="synthetic-interview", user_id="synthetic-user", status="completed",
                        input_snapshot={"checked": False, "count": 0, "nested": {"value": None}},
                    ))
                    await connection.execute(text(
                        "INSERT INTO telemetry_events "
                        "(id,interview_id,event_id,stage,status,clock_source,duration_ms,created_at) "
                        "VALUES ('synthetic-event','synthetic-interview','synthetic-event',"
                        "'judge','success','server',123.0,:created_at)"
                    ), {"created_at": datetime(2026, 11, 17, tzinfo=UTC)})
                columns = await connection.run_sync(
                    lambda sync: {column["name"] for column in inspect(sync).get_columns("telemetry_events")}
                )
                assert ("response_kind" in columns) is not seed_legacy
                if assert_records:
                    rows = (await connection.execute(text("SELECT id,status,input_snapshot FROM interviews"))).all()
                    assert rows == [("synthetic-interview", "completed", {"checked": False, "count": 0, "nested": {"value": None}})]
                    events = (await connection.execute(text("SELECT id,duration_ms,response_kind FROM telemetry_events"))).all()
                    assert events == [("synthetic-event", 123.0, "normal_question")]
                    assert (await connection.execute(text("SELECT version_num FROM alembic_version"))).scalar_one() != "d16a819c7d42"
        finally:
            await migration_engine.dispose()

    with postgres_database() as database_url:
        legacy = tmp_path / "legacy"
        migrate(database_url, legacy, "upgrade", "d16a819c7d42")
        asyncio.run(inspect_database(database_url, seed_legacy=True))
        migrate(database_url, legacy, "upgrade", "head")
        migrate(database_url, legacy, "upgrade", "head")
        asyncio.run(inspect_database(database_url, assert_records=True))
    with postgres_database() as database_url:
        fresh = tmp_path / "fresh"
        migrate(database_url, fresh, "upgrade", "head")
        migrate(database_url, fresh, "upgrade", "head")
        asyncio.run(inspect_database(database_url))
