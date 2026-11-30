"""Connection loss must cross the framework boundary using the session protocol."""

from typing import cast

import pytest
from fastapi import WebSocket, WebSocketDisconnect

from app.modules.interviews.contracts import ConnectionClosed
from app.modules.interviews.transport import WebSocketChannel


class DisconnectedSocket:
    async def accept(self):
        raise WebSocketDisconnect(1006)

    async def close(self, code: int):
        raise WebSocketDisconnect(1006)

    async def send_json(self, event: dict):
        raise WebSocketDisconnect(1006)

    async def receive(self):
        raise WebSocketDisconnect(1006)


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["open", "close", "send", "receive"])
async def test_transport_normalizes_disconnect_during_every_channel_operation(operation):
    channel = WebSocketChannel(cast(WebSocket, DisconnectedSocket()))
    with pytest.raises(ConnectionClosed):
        if operation == "open":
            await channel.open()
        elif operation == "close":
            await channel.close(1000)
        elif operation == "send":
            await channel.send_event({"type": "session.snapshot", "seq": 1, "data": {}})
        else:
            await channel.receive_message()
