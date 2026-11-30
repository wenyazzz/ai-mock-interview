"""Transport invariants; no claim of upstream provider or device calibration."""

import asyncio
import json
import uuid

import pytest
from starlette.websockets import WebSocketDisconnect
from test_interview_flow import client as flow_client
from test_interview_flow import create_ready

from app.core.database import async_session
from app.core.errors import AppError
from app.integrations.speech.realtime import (
    FixedHostConnect,
    TranscriptSegments,
    realtime_url,
    transcription_session,
)
from app.model_registry import Interview
from app.modules.interviews import service as interviews
from app.modules.interviews import speech_service as realtime

client = flow_client


def test_realtime_route_is_explicit_same_host_and_never_redirects():
    assert realtime_url("https://speech.example/v1") == "wss://speech.example/v1/realtime?intent=transcription"
    assert realtime_url("http://localhost:8080/v1") == "ws://localhost:8080/v1/realtime?intent=transcription"
    with pytest.raises(AppError):
        realtime_url("https://key@other.example/v1")
    with pytest.raises(AppError):
        realtime_url("https://speech.example/v1?key=secret")
    error = ValueError("redirect")
    assert FixedHostConnect("wss://speech.example/v1/realtime").process_redirect(error) is error


def test_transcription_ga_configuration_has_no_response_generation():
    payload = transcription_session("gpt-4o-mini-transcribe")
    assert payload["type"] == "session.update"
    assert payload["session"]["type"] == "transcription"
    assert payload["session"]["audio"]["input"]["format"] == {"type": "audio/pcm", "rate": 24000}
    assert payload["session"]["audio"]["input"]["transcription"]["model"] == "gpt-4o-mini-transcribe"


def test_final_segments_follow_committed_order_without_replacing_final_text():
    segments = TranscriptSegments()
    segments.committed("b", "a")
    segments.complete("b", "验证边界。")
    segments.committed("a", None)
    assert segments.pending
    segments.complete("a", "先复现，")
    assert segments.text() == "先复现，验证边界。"
    assert not segments.pending
    assert not segments.complete("a", "重复覆盖")
    assert segments.text() == "先复现，验证边界。"


def test_ticket_audio_commit_and_final_ack_use_fixed_attempt_without_exposing_credentials(client, monkeypatch):
    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)

    async def configure():
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            routes = dict(interview.model_routes_snapshot)
            routes["speech_settings"] = {"asr": "openai", "asr_transport": "realtime", "asr_realtime_model": "gpt-4o-mini-transcribe"}
            routes["asr"] = {"base_url": "https://speech.example/v1", "model": "batch-model", "api_key_enc": None}
            interview.model_routes_snapshot = routes
            await db.commit()
        snapshot = await interviews.snapshot(iid)
        body = {"question_turn_id": snapshot["current_turn_id"], "attempt_id": str(uuid.uuid4()), "session_version": snapshot["session_version"], "mode": "voice"}
        ack = await interviews.begin_answer(iid, body, str(uuid.uuid4()))
        return {"question_turn_id": body["question_turn_id"], "attempt_id": body["attempt_id"], "session_version": ack["session_version"]}

    attempt = client.portal.call(configure)
    sent = []

    class Upstream:
        def __init__(self):
            self.events = asyncio.Queue()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def __aiter__(self):
            return self

        async def __anext__(self):
            return await self.events.get()

        async def send(self, value):
            event = json.loads(value)
            sent.append(event)
            if event["type"] == "session.update":
                await self.events.put(json.dumps({"type": "session.updated"}))
            elif event["type"] == "input_audio_buffer.commit":
                for response in [
                    {"type": "input_audio_buffer.committed", "event_id": "e1", "item_id": "a", "previous_item_id": None},
                    {"type": "conversation.item.input_audio_transcription.delta", "event_id": "e2", "item_id": "a", "delta": "先复现"},
                    {"type": "conversation.item.input_audio_transcription.completed", "event_id": "e3", "item_id": "a", "transcript": "先复现，再验证。"},
                    {"type": "conversation.item.input_audio_transcription.completed", "event_id": "e3", "item_id": "a", "transcript": "重复内容"},
                ]:
                    await self.events.put(json.dumps(response))

    def connect(uri, **options):
        assert uri == "wss://speech.example/v1/realtime?intent=transcription"
        return Upstream()

    monkeypatch.setattr(realtime, "FixedHostConnect", connect)
    issued = client.post(f"/api/v1/interviews/{iid}/speech-ticket", json=attempt)
    assert issued.status_code == 200, issued.text
    ticket = issued.json()["ticket"]
    with client.websocket_connect(f"/ws/interviews/{iid}/speech?ticket={ticket}") as socket:
        assert socket.receive_json()["type"] == "ready"
        socket.send_bytes(b"\0\0" * 960)
        socket.send_json({"type": "commit", "last_seq": 1})
        received = []
        while True:
            event = socket.receive_json()
            received.append(event)
            assert event["attempt_id"] == attempt["attempt_id"]
            if event["type"] == "complete":
                break
        assert received[-1]["transcript"] == "先复现，再验证。"
        assert sum(event["type"] == "final" for event in received) == 1
    assert ticket not in realtime._tickets
    assert sent[0]["session"]["audio"]["input"]["format"]["rate"] == 24000
    snapshot = client.portal.call(interviews.snapshot, iid)
    assert snapshot["attempt_id"] == attempt["attempt_id"]
    assert snapshot["attempt_status"] == "active"
    assert snapshot["candidate_turn_id"] is None
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/interviews/{iid}/speech?ticket={ticket}"):
            pass
