"""Tool registry and built-in tool modules."""

from __future__ import annotations

import inspect

from ..browser import profiles
from ..config import RaulConfig
from ..memory.archive import ConversationArchive
from . import browser, browser_launch, clock, history, memory, notes, system, timers
from .registry import Tool, ToolRegistry

_MODULES = (clock, notes, timers, system, browser, browser_launch, history, memory)


def _decorated(module: object) -> list[object]:
    functions = inspect.getmembers(module, inspect.isfunction)
    return [func for _, func in functions if hasattr(func, "__raul_tool__")]


def build_registry(config: RaulConfig, archive: ConversationArchive | None = None) -> ToolRegistry:
    """Register all built-in tools and apply their configuration."""
    notes.configure(config.paths.notes_dir)
    system.configure(
        config.tools.system.apps,
        browser_profile_dir=config.tools.system.browser_profile_dir,
    )
    history.configure(archive)
    memory.configure(archive)
    profiles.configure(config.tools.system.apps, config.paths.data_dir)

    registry = ToolRegistry()
    for module in _MODULES:
        registry.register_all(sorted(_decorated(module), key=lambda fn: fn.__raul_tool__.name))
    return registry


__all__ = ["Tool", "ToolRegistry", "build_registry"]
