from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from raul.config import RaulConfig
from raul.core.actions import Action
from raul.core.agent import Agent
from raul.safety.audit import AuditLog
from raul.safety.permissions import PermissionManager, Tier
from raul.tools.registry import ToolRegistry, tool


@tool("math.add", tier=Tier.SAFE, writes=False)
def add(a: int, b: int = 0) -> str:
    return str(a + b)


@tool("system.confirm_me", tier=Tier.CONFIRM, writes=False)
def confirm_me(name: str) -> str:
    return f"did {name}"


@tool("math.explode", tier=Tier.SAFE, writes=False)
def explode() -> str:
    raise RuntimeError("boom")


class FakeLLM:
    def __init__(self, actions: list[Action], answer: str = "Done, Sir.") -> None:
        self.actions = list(actions)
        self.answer = answer
        self.decisions: list[list[dict[str, Any]]] = []

    def decide(self, messages: list[dict[str, Any]]) -> Action:
        self.decisions.append(messages)
        if not self.actions:
            raise AssertionError("decide() called more times than scripted")
        return self.actions.pop(0)

    def stream_text(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float | None = None,
    ) -> Iterator[str]:
        yield from self.answer

    def token_count(self, messages: list[dict[str, Any]]) -> int:
        return 0

    def context_capacity(self) -> int:
        return 8192


def build_agent(
    tmp_path: Path,
    actions: list[Action],
    *,
    confirm: bool = True,
    max_iterations: int = 5,
    answer: str = "Done, Sir.",
) -> tuple[Agent, FakeLLM, AuditLog]:
    persona = tmp_path / "persona.md"
    persona.write_text("You are Raul.", encoding="utf-8")
    config = RaulConfig(persona_file=persona)
    config.llm.max_tool_iterations = max_iterations

    registry = ToolRegistry()
    registry.register(add)
    registry.register(confirm_me)
    registry.register(explode)

    permissions = PermissionManager(confirm=lambda _tool, _args: confirm)
    llm = FakeLLM(actions, answer=answer)
    audit = AuditLog(tmp_path / "audit.jsonl")
    agent = Agent(config, llm, registry, permissions, audit=audit)
    return agent, llm, audit


def test_tool_then_answer(tmp_path: Path) -> None:
    agent, llm, audit = build_agent(
        tmp_path,
        [
            Action(action="tool", tool="math.add", args={"a": 1, "b": 2}),
            Action(action="answer"),
        ],
    )
    result = agent.respond("add one and two")
    assert result.text == "Done, Sir."
    assert result.iterations == 2
    assert len(result.tool_events) == 1
    assert result.tool_events[0].result == "3"

    events = [json.loads(line) for line in audit.path.read_text().splitlines()]
    events = [e for e in events if e["event"] != "decision"]
    assert events[0]["event"] == "tool_call"
    assert events[0]["tool"] == "math.add"
    assert events[0]["validation_status"] == "valid"
    assert events[0]["permission_outcome"] == "approved"
    assert events[0]["execution_status"] == "ok"
    assert events[-1]["event"] == "turn"
    assert events[-1]["tools"] == ["math.add"]
    assert events[-1]["outcome"] == "completed"


def test_direct_answer(tmp_path: Path) -> None:
    agent, _, _ = build_agent(tmp_path, [Action(action="answer")], answer="At once, Sir.")
    result = agent.respond("hello")
    assert result.text == "At once, Sir."
    assert result.tool_events == []


def test_confirm_denied(tmp_path: Path) -> None:
    agent, _, _ = build_agent(
        tmp_path,
        [
            Action(action="tool", tool="system.confirm_me", args={"name": "browser"}),
            Action(action="answer"),
        ],
        confirm=False,
    )
    result = agent.respond("perform the confirmation test")
    assert result.tool_events[0].approved is False
    assert result.tool_events[0].ok is False
    assert "not approved" in result.tool_events[0].result


def test_tool_failure_marks_not_ok(tmp_path: Path) -> None:
    agent, _, audit = build_agent(
        tmp_path,
        [
            Action(action="tool", tool="math.explode", args={}),
            Action(action="answer"),
        ],
    )
    result = agent.respond("explode")
    event = result.tool_events[0]
    assert event.approved is True
    assert event.ok is False
    assert "boom" in event.result
    events = [json.loads(line) for line in audit.path.read_text().splitlines()]
    tool_calls = [event for event in events if event["event"] == "tool_call"]
    assert tool_calls[0]["execution_status"] == "failed"


def test_max_iterations_cutoff(tmp_path: Path) -> None:
    agent, _, audit = build_agent(
        tmp_path,
        [
            Action(action="tool", tool="math.add", args={"a": 1}),
            Action(action="tool", tool="math.add", args={"a": 2}),
        ],
        max_iterations=2,
    )
    result = agent.respond("loop forever")
    assert "could not complete" in result.text.lower()
    events = [json.loads(line) for line in audit.path.read_text().splitlines()]
    assert events[-1]["truncated"] is True


def test_streams_answer_tokens(tmp_path: Path) -> None:
    agent, _, _ = build_agent(tmp_path, [Action(action="answer")], answer="Yes.")
    chunks: list[str] = []
    agent.on_text = chunks.append
    agent.respond("hi")
    assert "".join(chunks) == "Yes."


def test_history_includes_tool_result(tmp_path: Path) -> None:
    agent, llm, _ = build_agent(
        tmp_path,
        [
            Action(action="tool", tool="math.add", args={"a": 2, "b": 2}),
            Action(action="answer"),
        ],
    )
    agent.respond("two plus two")
    last_decision = llm.decisions[-1]
    contents = " ".join(message["content"] for message in last_decision)
    assert "TOOL RESULT: math.add" in contents
    assert "4" in contents


def test_model_failure_keeps_completed_tool_and_audits_turn(tmp_path: Path) -> None:
    import pytest

    from raul.core.llm import LLMError

    agent, llm, audit = build_agent(
        tmp_path, [Action(action="tool", tool="math.add", args={"a": 2})]
    )
    original_decide = llm.decide

    def decide(messages):
        if not llm.actions:
            raise LLMError("disconnected")
        return original_decide(messages)

    llm.decide = decide
    with pytest.raises(LLMError):
        agent.respond("add two")
    history = agent.history.messages()
    assert "TOOL RESULT" in history[-2]["content"]
    assert "do not repeat" in history[-1]["content"]
    events = [json.loads(line) for line in audit.path.read_text().splitlines()]
    events = [e for e in events if e["event"] != "decision"]
    assert [event["event"] for event in events] == ["tool_call", "turn"]
    assert events[0]["execution_status"] == "ok"
    assert events[1]["outcome"] == "interrupted"
    llm.actions = [Action(action="answer")]
    assert agent.respond("what happened?").text == "Done, Sir."


def test_read_only_tool_does_not_require_explicit_request(tmp_path: Path) -> None:
    @tool("math.read", tier=Tier.SAFE, writes=False)
    def read_value() -> str:
        return "7"

    registry = ToolRegistry()
    registry.register(read_value)
    persona = tmp_path / "persona.md"
    persona.write_text("You are Raul.", encoding="utf-8")
    config = RaulConfig(persona_file=persona)
    config.llm.max_tool_iterations = 5
    agent = Agent(
        config,
        FakeLLM([Action(action="tool", tool="math.read", args={}), Action(action="answer")]),
        registry,
        PermissionManager(lambda _tool, _args: True),
    )
    result = agent.respond("read the value")
    assert result.tool_events[0].ok
