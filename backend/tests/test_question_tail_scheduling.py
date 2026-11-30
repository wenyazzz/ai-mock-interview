"""A candidate may submit immediately after approval while provider usage is still arriving."""

import asyncio
from types import SimpleNamespace

import pytest

from app.modules.interviews import service as interviews


@pytest.mark.asyncio
async def test_answer_during_usage_tail_is_scheduled_after_tail(monkeypatch):
    iid = "tail-race"
    record = SimpleNamespace(
        status="in_progress",
        engine_checkpoint={"pending_action": "interviewer", "pending_answer_id": "previous"},
    )
    approved, tail, judged = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls = []

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args):
            return record

    async def advance(_iid):
        calls.append(record.engine_checkpoint["pending_answer_id"])
        if len(calls) == 1:
            record.engine_checkpoint.update(pending_action=None, turn_state="awaiting_answer")
            approved.set()
            await tail.wait()
        else:
            record.engine_checkpoint["pending_action"] = None
            judged.set()

    monkeypatch.setattr(interviews, "async_session", Session)
    monkeypatch.setattr(interviews, "advance", advance)
    interviews.schedule_advance(iid)
    first = interviews._generating[iid]
    try:
        await asyncio.wait_for(approved.wait(), timeout=1)
        record.engine_checkpoint.update(
            pending_action="judge", pending_answer_id="new-answer", turn_state="judging"
        )
        interviews.schedule_advance(iid)
        assert interviews._generating[iid] is first
        tail.set()
        await asyncio.wait_for(judged.wait(), timeout=1)
        assert calls == ["previous", "new-answer"]
    finally:
        tail.set()
        await asyncio.gather(first, return_exceptions=True)
        if remaining := interviews._generating.get(iid):
            await asyncio.gather(remaining, return_exceptions=True)
        interviews._generating.pop(iid, None)
