"""Permission tiers and confirmation flow."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any


class Tier(StrEnum):
    SAFE = "safe"
    CONFIRM = "confirm"
    BLOCKED = "blocked"


class PermissionDenied(RuntimeError):
    """Raised when a tool is blocked or a confirmation is refused."""


ConfirmFn = Callable[[str, dict[str, Any]], bool]


def _deny(_tool: str, _args: dict[str, Any]) -> bool:
    return False


class PermissionManager:
    """Enforces the tier model. The model proposes; this code decides."""

    def __init__(self, confirm: ConfirmFn | None = None) -> None:
        self._confirm = confirm or _deny

    def authorize(
        self,
        tool: str,
        tier: Tier,
        args: dict[str, Any],
        *,
        requested: tuple[str, dict[str, Any]] | None = None,
    ) -> bool:
        if tier is Tier.BLOCKED:
            return False
        if requested == (tool, args):
            return True
        if tier is Tier.SAFE:
            return True
        return bool(self._confirm(tool, args))
