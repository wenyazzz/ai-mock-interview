"""Interview-scoped realtime transcription, independent of HTTP/WebSocket frameworks."""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session
from app.core.errors import AppError
from app.core.principals import Actor as User
from app.core.security import utcnow
from app.integrations.speech.realtime import (
    FixedHostConnect,
    TranscriptSegments,
    realtime_url,
    transcription_session,
)

from . import service as sessions
from . import speech_repository as repository
from .contracts import ConnectionClosed, SessionChannel
from .speech_schemas import SpeechTicketInput, SpeechTicketOutput

_tickets: dict[str, dict[str, Any]] = {}
_connections: dict[tuple[str, str], SessionChannel] = {}


async def speech_ticket(iid: str, body: SpeechTicketInput, db: AsyncSession, user: User):
    async with sessions._locks[iid]:
        interview = await sessions.owned(db, iid, user.id)
        cp = interview.engine_checkpoint
        speech = interview.model_routes_snapshot.get("speech_settings", {})
        if speech.get("asr") != "openai" or speech.get("asr_transport", "batch") != "realtime":
            raise AppError(
                409, "SPEECH_NOT_CONFIGURED", "本场没有启用实时转写协议，请按本场设置作答"
            )
        if (
            interview.status != "in_progress"
            or cp.get("attempt_status") != "active"
            or cp.get("attempt_id") != body.attempt_id
            or cp.get("current_turn_id") != body.question_turn_id
            or cp.get("session_version") != body.session_version
        ):
            raise AppError(409, "STALE_ATTEMPT", "请同步当前问题与作答后再开始实时识别")
        options = await sessions.frozen_speech_options(db, iid, user.id, "asr")
        config = options.get("resolved_config")
        if not config:
            raise AppError(409, "SPEECH_NOT_CONFIGURED", "本场实时语音配置缺失")
        # Store no decrypted key in tickets. Fetch the fixed route again on connection.
        realtime_url(config["base_url"])
        now = utcnow()
        for expired in [key for key, value in _tickets.items() if value["expires"] <= now]:
            _tickets.pop(expired, None)
        token = secrets.token_urlsafe(32)
        _tickets[token] = {
            "iid": iid,
            "user_id": user.id,
            **body.model_dump(),
            "expires": now + timedelta(seconds=60),
        }
    return SpeechTicketOutput(ticket=token)


async def realtime_socket(
    socket: SessionChannel, iid: str, ticket: str = "", origin: str | None = None
) -> None:
    claim = _tickets.pop(ticket, None)
    if (
        not claim
        or claim["iid"] != iid
        or claim["expires"] <= utcnow()
        or (
            origin
            and origin not in {value.strip() for value in settings.allowed_origins.split(",")}
        )
    ):
        await socket.close(code=4003)
        return
    pair = iid, claim["attempt_id"]
    await socket.open()
    old = _connections.get(pair)
    _connections[pair] = socket
    if old and old is not socket:
        try:
            await old.close(code=4001)
        except (RuntimeError, ConnectionClosed):
            pass
    generation_id = secrets.token_hex(16)
    seq = 0
    send_lock = asyncio.Lock()

    async def emit(kind: str, **values: Any) -> None:
        nonlocal seq
        async with send_lock:
            seq += 1
            await socket.send_event(
                {
                    "type": kind,
                    "seq": seq,
                    "attempt_id": claim["attempt_id"],
                    "question_turn_id": claim["question_turn_id"],
                    "generation_id": generation_id,
                    **values,
                }
            )

    async def current() -> bool:
        async with async_session() as db:
            interview = await repository.get_interview(db, iid)
            if (
                not interview
                or interview.user_id != claim["user_id"]
                or interview.deleted_at
                or interview.status != "in_progress"
            ):
                return False
            cp = interview.engine_checkpoint
            return (
                cp.get("current_turn_id") == claim["question_turn_id"]
                and cp.get("attempt_id") == claim["attempt_id"]
                and cp.get("attempt_status") == "active"
            )

    try:
        if not await current():
            await socket.close(code=4009)
            return
        async with async_session() as db:
            options = await sessions.frozen_speech_options(db, iid, claim["user_id"], "asr")
            config = copy.deepcopy(options["resolved_config"])
            interview = await repository.get_interview(db, iid)
            speech = interview.model_routes_snapshot["speech_settings"] if interview else {}
        uri = realtime_url(config["base_url"])
        headers = {"Authorization": "Bearer " + config["api_key"]} if config.get("api_key") else {}
        async with FixedHostConnect(
            uri,
            additional_headers=headers,
            open_timeout=10,
            close_timeout=2,
            max_size=1024 * 1024,
            ping_interval=20,
        ) as upstream:
            await upstream.send(
                json.dumps(
                    transcription_session(
                        speech.get("asr_realtime_model", "gpt-4o-mini-transcribe")
                    )
                )
            )
            segments = TranscriptSegments()
            ready = asyncio.Event()
            configuration_updated = asyncio.Event()
            changed = asyncio.Event()
            force_commit_pending = False
            bytes_since_commit = 0
            total_bytes = 0
            last_client_seq = 0
            committing = False
            seen_events: set[str] = set()

            async def receive_upstream() -> None:
                nonlocal force_commit_pending, bytes_since_commit
                async for raw in upstream:
                    event = json.loads(raw)
                    event_id = event.get("event_id")
                    if event_id and event_id in seen_events:
                        continue
                    if event_id:
                        seen_events.add(event_id)
                    if len(seen_events) > 20000:
                        raise AppError(502, "ASR_UNAVAILABLE", "实时识别事件超出本题限制")
                    kind = event.get("type", "")
                    item = str(event.get("item_id", ""))[:100]
                    if kind == "session.updated":
                        ready.set()
                        configuration_updated.set()
                    elif kind == "input_audio_buffer.committed":
                        segments.committed(item, event.get("previous_item_id"))
                        force_commit_pending = False
                        bytes_since_commit = 0
                        await emit(
                            "committed",
                            item_id=item,
                            previous_item_id=event.get("previous_item_id"),
                        )
                    elif kind == "conversation.item.input_audio_transcription.delta":
                        if item not in segments.final:
                            await emit(
                                "delta", item_id=item, delta=str(event.get("delta", ""))[:2000]
                            )
                    elif kind == "conversation.item.input_audio_transcription.completed":
                        transcript = str(event.get("transcript", ""))[:5000]
                        if segments.complete(item, transcript):
                            await emit(
                                "final",
                                item_id=item,
                                text=transcript,
                                transcript=segments.text(),
                                stable=not segments.pending,
                            )
                    elif kind in (
                        "input_audio_buffer.speech_started",
                        "input_audio_buffer.speech_stopped",
                    ):
                        await emit(
                            kind.rsplit(".", 1)[-1],
                            item_id=item,
                            audio_ms=event.get("audio_end_ms", event.get("audio_start_ms")),
                        )
                    elif kind == "error":
                        code = (event.get("error") or {}).get("code")
                        if committing and code in (
                            "input_audio_buffer_commit_empty",
                            "input_audio_buffer_commit_too_small",
                        ):
                            force_commit_pending = False
                        else:
                            raise AppError(
                                502,
                                "ASR_UNAVAILABLE",
                                "实时识别服务拒绝请求，请检查所选协议与模型；录音仍可恢复",
                            )
                    elif kind == "conversation.item.input_audio_transcription.failed":
                        raise AppError(502, "ASR_UNAVAILABLE", "实时识别未能完成，已保留录音与字幕")
                    changed.set()

            async def receive_client() -> None:
                nonlocal \
                    bytes_since_commit, \
                    total_bytes, \
                    last_client_seq, \
                    force_commit_pending, \
                    committing
                await asyncio.wait_for(ready.wait(), 10)
                await emit("ready", sample_rate=24000)
                while True:
                    message = await socket.receive_message()
                    if message is None:
                        return
                    audio = message if isinstance(message, bytes) else None
                    if audio is not None:
                        if committing or len(audio) < 8 or len(audio) > 96000 or len(audio) % 2:
                            raise AppError(422, "INVALID_AUDIO", "实时音频帧无效")
                        last_client_seq += 1
                        total_bytes += len(audio)
                        bytes_since_commit += len(audio)
                        if total_bytes > 240 * 24000 * 2 or (
                            last_client_seq % 50 == 1 and not await current()
                        ):
                            raise AppError(
                                409, "STALE_ATTEMPT", "当前实时作答已到边界，请提交已保留内容"
                            )
                        await upstream.send(
                            json.dumps(
                                {
                                    "type": "input_audio_buffer.append",
                                    "audio": base64.b64encode(audio).decode(),
                                }
                            )
                        )
                        continue
                    data = json.loads(message if isinstance(message, str) else "{}")
                    if data.get("type") == "cancel":
                        return
                    if (
                        data.get("type") != "commit"
                        or data.get("last_seq") != last_client_seq
                        or not await current()
                    ):
                        raise AppError(
                            409, "STALE_ATTEMPT", "音频提交顺序或作答状态已更新，请恢复后重试"
                        )
                    committing = True
                    async with asyncio.timeout(17):
                        configuration_updated.clear()
                        await upstream.send(
                            json.dumps(
                                {
                                    "type": "session.update",
                                    "session": {
                                        "type": "transcription",
                                        "audio": {"input": {"turn_detection": None}},
                                    },
                                }
                            )
                        )
                        await configuration_updated.wait()
                        force_commit_pending = True
                        await upstream.send(
                            json.dumps(
                                {
                                    "type": "input_audio_buffer.append",
                                    "audio": base64.b64encode(b"\0" * 4800).decode(),
                                }
                            )
                        )
                        await upstream.send(json.dumps({"type": "input_audio_buffer.commit"}))
                        while True:
                            changed.clear()
                            if not force_commit_pending and not segments.pending:
                                # Drain any preceding automatic VAD commit before final acceptance.
                                try:
                                    await asyncio.wait_for(changed.wait(), 0.35)
                                except TimeoutError:
                                    break
                            else:
                                await changed.wait()
                    await emit(
                        "complete",
                        transcript=segments.text(),
                        item_ids=segments.order,
                        last_seq=last_client_seq,
                    )
                    return

            incoming = asyncio.create_task(receive_upstream())
            outgoing = asyncio.create_task(receive_client())
            try:
                async with asyncio.timeout(270):
                    done, _ = await asyncio.wait(
                        {incoming, outgoing}, return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in done:
                        task.result()
                    if incoming in done and not outgoing.done():
                        raise AppError(
                            502, "ASR_UNAVAILABLE", "实时识别连接已结束，录音与字幕已保留"
                        )
            finally:
                incoming.cancel()
                outgoing.cancel()
                await asyncio.gather(incoming, outgoing, return_exceptions=True)
    except (ConnectionClosed, RuntimeError):
        pass
    except Exception:
        try:
            await emit(
                "error",
                code="ASR_UNAVAILABLE",
                message="实时识别未完成，录音和已有字幕已保留，可重试或使用文字",
            )
        except (RuntimeError, ConnectionClosed):
            pass
    finally:
        if _connections.get(pair) is socket:
            _connections.pop(pair, None)
        try:
            await socket.close(code=1000)
        except (RuntimeError, ConnectionClosed):
            pass
