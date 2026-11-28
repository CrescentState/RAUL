from __future__ import annotations

import pytest

from raul.safety.permissions import Tier
from raul.tools.registry import ToolError, ToolRegistry, UnknownTool, tool


@tool("math.add", description="Add two integers.")
def add(a: int, b: int = 0) -> str:
    return str(a + b)


@tool("system.secret", tier=Tier.BLOCKED)
def secret() -> str:
    return "nope"


@tool("system.confirm_me", tier=Tier.CONFIRM)
def confirm_me(name: str) -> str:
    return f"did {name}"


def make_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(add)
    registry.register(secret)
    registry.register(confirm_me)
    return registry


def test_schema_generated_from_type_hints() -> None:
    registry = make_registry()
    schema = registry.get("math.add").schema()
    assert schema["properties"]["a"]["type"] == "integer"
    assert "b" in schema["properties"]
    assert schema["required"] == ["a"]


def test_call_executes() -> None:
    registry = make_registry()
    assert registry.call("math.add", {"a": 2, "b": 3}) == "5"


def test_bad_args_raise_tool_error() -> None:
    registry = make_registry()
    with pytest.raises(ToolError):
        registry.call("math.add", {"a": "not an int"})


def test_unknown_tool() -> None:
    registry = make_registry()
    with pytest.raises(UnknownTool):
        registry.get("does.not.exist")


def test_blocked_excluded_from_catalog() -> None:
    registry = make_registry()
    names = {entry["name"] for entry in registry.catalog()}
    assert "math.add" in names
    assert "system.confirm_me" in names
    assert "system.secret" not in names


def test_duplicate_registration_rejected() -> None:
    registry = make_registry()
    with pytest.raises(ToolError):
        registry.register(add)


def test_default_tool_is_effectful() -> None:
    assert make_registry().get("math.add").writes is True


def test_read_only_tool_can_opt_out() -> None:
    @tool("clock.now", writes=False)
    def now() -> str:
        return "now"

    registry = ToolRegistry()
    registry.register(now)
    assert registry.get("clock.now").writes is False
