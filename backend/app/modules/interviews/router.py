from __future__ import annotations

from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    Query,
    Request,
    UploadFile,
    WebSocket,
)
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import current_user
from app.core.errors import AppError
from app.core.principals import Actor as User
from app.modules.interviews.schemas import (
    AppendInput,
    AppendOutput,
    AudioOutput,
    CompletionInput,
    CompletionOutput,
    EventBatch,
    EventReceipt,
    InterviewInput,
    InterviewList,
    InterviewOutput,
    MetricsOutput,
    ResolveInput,
    ResolveOutput,
    ResumeInput,
    RevisionInput,
    RevisionList,
    RevisionOutput,
    TaskInput,
    TaskOutput,
    TextOutput,
    TicketInput,
    TicketOutput,
    TranscriptOutput,
)
from app.modules.model_config.service import SpeechSettings, SpeechSynthesisInput

from . import service
from .contracts import ConnectionClosed
from .transport import WebSocketChannel, audio_upload

Db = Annotated[AsyncSession, Depends(get_db)]
Actor = Annotated[User, Depends(current_user)]
router = APIRouter()
ws_router = APIRouter(tags=["interview-socket"])


@ws_router.websocket("/ws/interviews/{iid}")
async def interview_socket(socket: WebSocket, iid: str, ticket: str = ""):
    try:
        await service.interview_socket(WebSocketChannel(socket), iid, ticket)
    except ConnectionClosed:
        return


@router.post("/interviews", status_code=201, response_model=InterviewOutput, tags=["interviews"])
async def create_interview(
    body: InterviewInput,
    db: Db,
    user: Actor,
    idempotency_key: Annotated[str | None, Header()] = None,
):
    return await service.create_interview(
        body=body, db=db, user=user, idempotency_key=idempotency_key
    )


@router.get("/interviews", response_model=InterviewList, tags=["interviews"])
async def list_interviews(
    db: Db,
    user: Actor,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    type: str | None = None,
    position_id: str | None = None,
    status: str | None = None,
):
    return await service.list_interviews(
        db=db,
        user=user,
        cursor=cursor,
        limit=limit,
        type=type,
        position_id=position_id,
        status=status,
    )


@router.get("/interviews/{iid}", response_model=InterviewOutput, tags=["interviews"])
async def get_interview(iid: str, db: Db, user: Actor):
    return await service.get_interview(iid=iid, db=db, user=user)


@router.get("/interviews/{iid}/transcript", response_model=TranscriptOutput, tags=["interviews"])
async def transcript(iid: str, db: Db, user: Actor):
    return await service.transcript(iid=iid, db=db, user=user)


@router.post("/interviews/{iid}/cancel", response_model=InterviewOutput, tags=["interviews"])
async def cancel_interview(iid: str, db: Db, user: Actor):
    return await service.cancel_interview(iid=iid, db=db, user=user)


@router.post("/interviews/{iid}/end", response_model=InterviewOutput, tags=["interviews"])
async def end_interview(iid: str, db: Db, user: Actor):
    return await service.end_interview(iid=iid, db=db, user=user)


@router.delete("/interviews/{iid}", status_code=204, tags=["interviews"])
async def delete_interview(iid: str, db: Db, user: Actor):
    return await service.delete_interview(iid=iid, db=db, user=user)


@router.post("/interviews/{iid}/ws-ticket", response_model=TicketOutput, tags=["interviews"])
async def ws_ticket(iid: str, body: TicketInput, db: Db, user: Actor):
    return await service.ws_ticket(iid=iid, body=body, db=db, user=user)


@router.post("/interviews/{iid}/resume", response_model=InterviewOutput, tags=["interviews"])
async def resume_interview(iid: str, body: ResumeInput, db: Db, user: Actor):
    return await service.resume_interview(iid=iid, body=body, db=db, user=user)


@router.put(
    "/interviews/{iid}/turns/{turn_id}/audio", response_model=AudioOutput, tags=["interviews"]
)
async def upload_audio(iid: str, turn_id: str, request: Request, db: Db, user: Actor):
    return await service.upload_audio(
        iid=iid, turn_id=turn_id, upload=audio_upload(request), db=db, user=user
    )


@router.get(
    "/interviews/{iid}/turns/{turn_id}/audio", response_class=FileResponse, tags=["interviews"]
)
async def download_audio(iid: str, turn_id: str, db: Db, user: Actor):
    download = await service.download_audio(iid=iid, turn_id=turn_id, db=db, user=user)
    return FileResponse(download.path, headers=download.headers)


@router.get("/interviews/{iid}/speech-settings", response_model=SpeechSettings, tags=["interviews"])
async def interview_speech_settings(iid: str, db: Db, user: Actor):
    return await service.interview_speech_settings(iid=iid, db=db, user=user)


@router.post("/speech/transcribe", response_model=TextOutput, tags=["interviews"])
async def speech_transcription(
    db: Db,
    user: Actor,
    file: UploadFile = File(...),
    config_id: str | None = Form(None),
    model: str | None = Form(None),
    base_url: str | None = Form(None),
    api_key: str | None = Form(None),
    interview_id: str | None = Form(None),
):
    content = await file.read(20 * 1024 * 1024 + 1)
    if len(content) > 20 * 1024 * 1024:
        raise AppError(422, "FILE_TOO_LARGE", "录音不能超过 20 MB")
    return await service.speech_transcription(
        db=db,
        user=user,
        content=content,
        content_type=file.content_type or "application/octet-stream",
        filename=file.filename or "audio",
        config_id=config_id,
        model=model,
        base_url=base_url,
        api_key=api_key,
        interview_id=interview_id,
    )


@router.post(
    "/speech/synthesize",
    response_class=Response,
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}}},
    tags=["interviews"],
)
async def speech_synthesis(body: SpeechSynthesisInput, db: Db, user: Actor):
    content, mime = await service.speech_synthesis(body=body, db=db, user=user)
    return Response(content, media_type=mime, headers={"Cache-Control": "no-store"})


@router.post("/speech/synthesize/stream", response_class=StreamingResponse, tags=["interviews"])
async def speech_synthesis_stream(body: SpeechSynthesisInput, db: Db, user: Actor):
    content, mime = await service.speech_synthesis_stream(body=body, db=db, user=user)
    return StreamingResponse(content, media_type=mime, headers={"Cache-Control": "no-store"})


@router.post(
    "/interviews/{iid}/turns/{turn_id}/revisions",
    response_model=RevisionOutput,
    status_code=201,
    tags=["evidence"],
)
async def revise_answer(
    iid: str, turn_id: str, body: RevisionInput, tasks: BackgroundTasks, db: Db, user: Actor
):
    return await service.revise_answer(
        iid=iid, turn_id=turn_id, body=body, defer=tasks.add_task, db=db, user=user
    )


@router.get(
    "/interviews/{iid}/turns/{turn_id}/revisions", response_model=RevisionList, tags=["evidence"]
)
async def list_revisions(
    iid: str,
    turn_id: str,
    db: Db,
    user: Actor,
    limit: int = Query(default=50, ge=1, le=100),
    before: int | None = Query(default=None, ge=2),
):
    return await service.list_revisions(
        iid=iid, turn_id=turn_id, db=db, user=user, limit=limit, before=before
    )


@router.post(
    "/interviews/{iid}/answers/append",
    response_model=AppendOutput,
    status_code=201,
    tags=["evidence"],
)
async def append_answer(iid: str, body: AppendInput, tasks: BackgroundTasks, db: Db, user: Actor):
    return await service.append_answer(iid=iid, body=body, defer=tasks.add_task, db=db, user=user)


@router.post(
    "/interviews/{iid}/tasks/{topic_id}/submissions",
    response_model=TaskOutput,
    tags=["interview-controls"],
)
async def submit_task(iid: str, topic_id: str, body: TaskInput, db: Db, user: Actor):
    return await service.submit_task(iid=iid, topic_id=topic_id, body=body, db=db, user=user)


@router.post(
    "/interviews/{iid}/controls/{control_id}/resolve",
    response_model=ResolveOutput,
    tags=["semantic-controls"],
)
async def resolve_control(
    iid: str, control_id: str, body: ResolveInput, tasks: BackgroundTasks, db: Db, user: Actor
):
    return await service.resolve_control(
        iid=iid, control_id=control_id, body=body, defer=tasks.add_task, db=db, user=user
    )


@router.post(
    "/interviews/{iid}/turn-completion", response_model=CompletionOutput, tags=["semantic-controls"]
)
async def turn_completion(iid: str, body: CompletionInput, db: Db, user: Actor):
    """A provisional result, never evidence. Its transcript revision must still match at capture."""
    return await service.turn_completion(iid=iid, body=body, db=db, user=user)


@router.post(
    "/interviews/{iid}/telemetry", response_model=EventReceipt, tags=["interview-telemetry"]
)
async def collect_events(iid: str, body: EventBatch, db: Db, user: Actor):
    return await service.collect_events(iid=iid, body=body, db=db, user=user)


@router.get(
    "/interviews/{iid}/telemetry/metrics",
    response_model=MetricsOutput,
    tags=["interview-telemetry"],
)
async def get_metrics(iid: str, db: Db, user: Actor):
    return await service.get_metrics(iid=iid, db=db, user=user)
