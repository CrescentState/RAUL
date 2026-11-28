"""The action protocol shared by the agent loop and the LLM client.

Every model turn is constrained to a single JSON object describing either a
tool call or a final answer. This keeps parsing reliable on small models.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class ActionParseError(ValueError):
    """Raised when the model output is not a valid action object."""


class Action(BaseModel):
    action: Literal["tool", "answer"]
    tool: str = ""
    args: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _normalise(self) -> Action:
        if self.action == "tool" and not self.tool:
            raise ValueError("a tool action requires a tool name")
        if self.action == "answer":
            self.tool = ""
            self.args = {}
        return self


ACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["tool", "answer"]},
        "tool": {"type": "string"},
        "args": {"type": "object"},
    },
    "required": ["action", "tool", "args"],
    "additionalProperties": False,
}


def parse_action(content: str) -> Action:
    """Parse a model response into an :class:`Action`."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()

    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ActionParseError(f"no JSON object in model output: {content!r}") from None
        try:
            payload = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ActionParseError(f"invalid JSON from model: {exc}") from exc

    if not isinstance(payload, dict):
        raise ActionParseError(f"expected a JSON object, got {type(payload).__name__}")

    try:
        return Action.model_validate(payload)
    except ValueError as exc:
        raise ActionParseError(str(exc)) from exc
