"""Shared per-session coordination, independent of service import order."""

import asyncio
from collections import defaultdict
from typing import Any

from .contracts import SessionChannel

locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

tickets: dict[str, dict[str, Any]] = {}
connections: dict[str, SessionChannel] = {}
send_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
generating: dict[str, asyncio.Task[None]] = {}
disconnects: dict[str, Any] = {}
completion_locks: dict[str, asyncio.Lock] = {}
