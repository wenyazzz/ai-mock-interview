"""Explicit development test provider; never selected implicitly."""
from typing import Any


def respond(task: str, payload: dict[str, Any]) -> dict[str, Any] | str:

    return "连接正常。"
