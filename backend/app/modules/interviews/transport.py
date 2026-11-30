"""HTTP/WebSocket adaptation; all session decisions stay in the service."""

from typing import Any

from fastapi import Request, WebSocket, WebSocketDisconnect

from .contracts import AudioUpload, ConnectionClosed


def audio_upload(request: Request) -> AudioUpload:
    return AudioUpload(request.headers.get("content-type", ""), request.stream())


class WebSocketChannel:
    def __init__(self, socket: WebSocket):
        self.socket = socket

    async def open(self) -> None:
        try:
            await self.socket.accept()
        except WebSocketDisconnect as exc:
            raise ConnectionClosed from exc

    async def close(self, code: int) -> None:
        try:
            await self.socket.close(code=code)
        except WebSocketDisconnect as exc:
            raise ConnectionClosed from exc

    async def send_event(self, event: dict[str, Any]) -> None:
        try:
            await self.socket.send_json(event)
        except WebSocketDisconnect as exc:
            raise ConnectionClosed from exc

    async def receive_message(self) -> str | bytes | None:
        try:
            message = await self.socket.receive()
        except WebSocketDisconnect as exc:
            raise ConnectionClosed from exc
        if message["type"] == "websocket.disconnect":
            return None
        if message.get("bytes") is not None:
            return message["bytes"]
        return message.get("text", "")
