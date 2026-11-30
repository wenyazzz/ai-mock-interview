"""OpenAI transcription protocol and fixed-host WebSocket connector."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

from websockets.asyncio.client import connect

from app.core.errors import AppError
from app.core.urls import runtime_provider_url


class FixedHostConnect(connect):
    """A configured provider cannot redirect this interview's audio or credentials."""

    def process_redirect(self, exc: Exception) -> Exception | str:
        return exc


def realtime_url(base_url: str) -> str:
    parsed = urlsplit(base_url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise AppError(422, "VALIDATION_FAILED", "实时识别需要不含凭据和查询参数的语音服务地址")
    parsed = urlsplit(runtime_provider_url(base_url))
    return urlunsplit(
        (
            "wss" if parsed.scheme == "https" else "ws",
            parsed.netloc,
            parsed.path.rstrip("/") + "/realtime",
            urlencode({"intent": "transcription"}),
            "",
        )
    )


def transcription_session(model: str) -> dict[str, Any]:
    return {
        "type": "session.update",
        "session": {
            "type": "transcription",
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "transcription": {"model": model, "language": "zh"},
                    "noise_reduction": {"type": "near_field"},
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.5,
                        "prefix_padding_ms": 300,
                        "silence_duration_ms": 500,
                    },
                }
            },
        },
    }


class TranscriptSegments:
    """Completed events can arrive out of order; committed links define spoken order."""

    def __init__(self) -> None:
        self.order: list[str] = []
        self.previous: dict[str, str | None] = {}
        self.final: dict[str, str] = {}

    def committed(self, item_id: str, previous: str | None) -> None:
        if item_id not in self.order:
            self.order.append(item_id)
        self.previous[item_id] = previous

    def complete(self, item_id: str, text: str) -> bool:
        if item_id in self.final:
            return False
        self.final[item_id] = text
        return True

    def text(self) -> str:
        remaining = set(self.order)
        ordered: list[str] = []
        while remaining:
            ready = next(
                (
                    item
                    for item in self.order
                    if item in remaining and self.previous.get(item) not in remaining
                ),
                None,
            )
            if ready is None:
                break
            ordered.append(ready)
            remaining.remove(ready)
        return "".join(self.final.get(item, "") for item in ordered)

    @property
    def pending(self) -> bool:
        return any(item not in self.final for item in self.order)
