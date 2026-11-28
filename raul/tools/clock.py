"""Time and date tools."""

from __future__ import annotations

from datetime import datetime

from .registry import tool


@tool("clock.now", description="Get the current local date and time.", writes=False)
def now() -> str:
    """Return the current local date and time."""
    return datetime.now().astimezone().strftime("%A, %d %B %Y at %H:%M %Z")
