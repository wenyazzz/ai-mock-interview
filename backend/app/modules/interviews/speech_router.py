"""HTTP and WebSocket adapters for interview-scoped realtime transcription."""

from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import current_user
from app.core.principals import Actor as User

from . import speech_service
from .contracts import ConnectionClosed
from .speech_schemas import SpeechTicketInput, SpeechTicketOutput
from .transport import WebSocketChannel

router = APIRouter(tags=["realtime-speech"])
ws_router = APIRouter(tags=["realtime-speech"])


@router.post("/interviews/{iid}/speech-ticket", response_model=SpeechTicketOutput)
async def speech_ticket(
    iid: str,
    body: SpeechTicketInput,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[User, Depends(current_user)],
):
    return await speech_service.speech_ticket(iid, body, db, user)


@ws_router.websocket("/ws/interviews/{iid}/speech")
async def realtime_socket(socket: WebSocket, iid: str, ticket: str = "") -> None:
    try:
        await speech_service.realtime_socket(
            WebSocketChannel(socket), iid, ticket, socket.headers.get("origin")
        )
    except ConnectionClosed:
        return
