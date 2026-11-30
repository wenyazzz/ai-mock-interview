"""Transport-independent view of an authenticated account."""

from datetime import datetime
from typing import Any, Protocol


class Actor(Protocol):
    id: str
    username: str
    nickname: str
    role: str
    recruitment_stage: str
    target_city: str
    settings: dict[str, Any]
    status: str
    created_at: datetime
