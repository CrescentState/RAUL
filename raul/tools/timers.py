"""In-memory timers (persistence arrives with the M2 database)."""

from __future__ import annotations

import itertools
import threading
from datetime import datetime, timedelta
from typing import Annotated, Any

from pydantic import Field

from .registry import tool

_notify = None

_timers: dict[str, dict[str, Any]] = {}
_counter = itertools.count(1)
_lock = threading.Lock()


def configure(notify=None):
    global _notify
    _notify = notify


def _fire(timer_id: str, label: str) -> None:
    with _lock:
        if _timers.pop(timer_id, None) is None:
            return
    message = f"TIMER: {label or 'timer'} finished."
    if _notify:
        _notify(message)
    else:
        print(f"\n[RAUL] {message}", flush=True)


@tool("timers.set", description="Start a timer that announces when it ends.")
def set_timer(
    seconds: Annotated[int, Field(gt=0, le=threading.TIMEOUT_MAX)], label: str = ""
) -> str:
    """Start a timer for the given number of seconds."""
    if not 0 < seconds <= threading.TIMEOUT_MAX:
        raise ValueError(f"seconds must be positive and at most {threading.TIMEOUT_MAX}")
    timer_id = f"t{next(_counter)}"
    handle = threading.Timer(seconds, _fire, args=(timer_id, label))
    handle.daemon = True
    with _lock:
        _timers[timer_id] = {
            "handle": handle,
            "label": label,
            "seconds": seconds,
            "due": datetime.now() + timedelta(seconds=seconds),
        }
    handle.start()
    suffix = f" ({label})" if label else ""
    return f"Timer {timer_id} set for {seconds} seconds{suffix}."


@tool("timers.list", description="List active timers.", writes=False)
def list_timers() -> str:
    """List active timers."""
    with _lock:
        items = list(_timers.items())
    if not items:
        return "No active timers."
    return "\n".join(
        f"{timer_id}: {info['label'] or 'timer'} ({info['seconds']}s)" for timer_id, info in items
    )


@tool("timers.cancel", description="Cancel an active timer by its id.")
def cancel(timer_id: str) -> str:
    """Cancel a running timer."""
    with _lock:
        info = _timers.pop(timer_id, None)
    if info is None:
        return f"No timer named {timer_id}."
    info["handle"].cancel()
    return f"Cancelled {timer_id}."
