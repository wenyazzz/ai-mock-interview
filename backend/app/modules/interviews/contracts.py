"""Transport-neutral inputs used by interview application services."""

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

DeferredCall = Callable[..., None]


class ConnectionClosed(Exception):
    """The remote participant closed their session channel."""


class SessionChannel(Protocol):
    async def open(self) -> None: ...
    async def close(self, code: int) -> None: ...
    async def send_event(self, event: dict[str, Any]) -> None: ...
    async def receive_message(self) -> str | bytes | None: ...


@dataclass(frozen=True)
class AudioUpload:
    content_type: str
    chunks: AsyncIterator[bytes]


@dataclass(frozen=True)
class FileDownload:
    path: Path
    headers: dict[str, str]
