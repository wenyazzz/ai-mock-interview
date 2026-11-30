"""Model proposals for conversational controls; only candidate-confirmed text revises evidence."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ControlAction = Literal[
    "answer", "thinking", "clarify", "supplement", "self_correction", "transcription_correction"
]


class DialogueAction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action: ControlAction = "answer"
    confidence: float = Field(default=0, ge=0, le=1)
    contains_answer: bool = True
    target_turn_id: str | None = Field(default=None, max_length=100)
    request_quote: str = Field(default="", max_length=1500)


class TurnCompletion(BaseModel):
    model_config = ConfigDict(extra="ignore")
    decision: Literal["complete", "continue", "thinking", "unknown"] = "unknown"
    confidence: float = Field(default=0, ge=0, le=1)


def checked_action(proposal: dict, text: str) -> DialogueAction:
    action = DialogueAction.model_validate(proposal)
    if action.action == "answer" or action.confidence < 0.65:
        return DialogueAction()
    if not action.request_quote.strip() or action.request_quote not in text:
        return DialogueAction()
    # Mixed thinking + technical substance remains a normal answer with its evidence intact.
    if action.contains_answer and action.action in ("thinking", "clarify"):
        return DialogueAction()
    if action.action in ("thinking", "clarify"):
        # A model's contains_answer=false is not enough to discard unquoted speech.
        # Partial control requests embedded in a longer answer remain intact.
        def normalize(value: str) -> str:
            return re.sub(r"[\s，。！？；、:：!?,.;]", "", value)

        if normalize(action.request_quote) != normalize(text):
            return DialogueAction()
    return action
