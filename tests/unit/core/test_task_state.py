from pathlib import Path
from threading import Event

from raul.config import RaulConfig
from raul.core.agent import Agent
from raul.safety.permissions import PermissionManager
from raul.tools.registry import ToolRegistry, tool


class NoModel:
    def decide(self, *_):
        raise AssertionError("Model not needed")


def test_cancellation_between_tools_preserves_completed_result():
    stopped = Event()
    effects = []

    @tool("system.open_app")
    def open_app(name: str):
        effects.append(name)
        stopped.set()
        return "opened " + name

    registry = ToolRegistry()
    registry.register(open_app)
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), NoModel(), registry, PermissionManager()
    )
    result = agent.respond("open editor then open files", cancel_event=stopped)
    assert effects == ["editor"]
    assert result.status == "cancelled"
    assert result.tool_events[0].result == "opened editor"
    assert "not undone" in result.text
