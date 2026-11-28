"""Structured presentation state shared by the agent and terminal interfaces."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Choice:
    id: str
    label: str


@dataclass(frozen=True)
class Clarification:
    id: str
    prompt: str
    choices: tuple[Choice, ...]
    expires_at: float


class TurnCancelled(Exception):
    """Cooperative cancellation at a safe boundary, never a tool rollback."""
