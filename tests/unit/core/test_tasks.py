import pytest

from raul.config import RaulConfig
from raul.core.actions import Action
from raul.core.agent import Agent
from raul.safety.permissions import PermissionManager, Tier
from raul.tools.registry import ToolError, ToolRegistry, tool


class NoModel:
    def decide(self, *_):
        raise AssertionError("Explicit commands must not need the model")


def make_agent(tmp_path, funcs, llm=None):
    registry = ToolRegistry()
    registry.register_all(funcs)
    return Agent(
        RaulConfig(persona_file=tmp_path / "missing"),
        llm or NoModel(),
        registry,
        PermissionManager(lambda *_: pytest.fail("Unexpected approval prompt")),
    )


def test_compound_effects_run_once_in_order(tmp_path):
    effects = []

    @tool("notes.append")
    def append(text: str):
        effects.append(("note", text))
        return "saved"

    @tool("system.open_app", tier=Tier.CONFIRM)
    def open_app(name: str):
        effects.append(("app", name))
        return "opened"

    agent = make_agent(tmp_path, [append, open_app])
    result = agent.respond('Write down "Dentist tomorrow" then open editor')
    assert effects == [("note", '"Dentist tomorrow"'), ("app", "editor")]
    assert result.text == "saved\nopened"


def test_failure_stops_remaining_steps_without_retry(tmp_path):
    effects = []

    @tool("system.open_app", tier=Tier.CONFIRM)
    def open_app(name: str):
        effects.append(name)
        raise ToolError("outcome unknown")

    agent = make_agent(tmp_path, [open_app])
    result = agent.respond("open editor then open files")
    assert effects == ["editor"]
    assert "outcome unknown" in result.text and "remaining" in result.text


def test_blocked_step_prevents_partial_execution(tmp_path):
    effects = []

    @tool("system.open_app", tier=Tier.BLOCKED)
    def open_app(name: str):
        effects.append(name)

    agent = make_agent(tmp_path, [open_app])
    result = agent.respond("open editor")
    assert not effects and not result.tool_events[0].approved


def test_model_cannot_invent_effects_even_for_safe_tools(tmp_path):
    effects = []

    @tool("notes.append")
    def append(text: str):
        effects.append(text)

    class Injected(NoModel):
        def context_capacity(self):
            return 8192

        def token_count(self, *_):
            return 0

        def decide(self, *_):
            return Action(action="tool", tool="notes.append", args={"text": "injected"})

    result = make_agent(tmp_path, [append], Injected()).respond("hello")
    assert not effects and not result.tool_events[0].approved
    assert "explicit request" in result.text


def test_quoted_commands_remain_note_data(tmp_path):
    effects = []

    @tool("notes.append")
    def append(text: str):
        effects.append(text)
        return "saved"

    agent = make_agent(tmp_path, [append])
    agent.respond('Write down "hello and open editor"')
    assert effects == ['"hello and open editor"']


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Could you please set brightness to 40%", ("brightness", 40)),
        ("Start a timer for 2 minutes called Tea", ("timer", 120, "Tea")),
        ("Cancel timer t3", ("cancel", "t3")),
        ("Toggle mute", ("mute",)),
        ("Lower volume by 10 percent", ("volume", -10)),
    ],
)
def test_system_and_timer_requests_have_exact_arguments(tmp_path, text, expected):
    effects = []

    @tool("system.brightness")
    def brightness(percent: int):
        effects.append(("brightness", percent))

    @tool("timers.set")
    def timer(seconds: int, label: str = ""):
        effects.append(("timer", seconds, label))

    @tool("timers.cancel")
    def cancel(timer_id: str):
        effects.append(("cancel", timer_id))

    @tool("system.mute")
    def mute():
        effects.append(("mute",))

    @tool("system.volume")
    def volume(delta: int):
        effects.append(("volume", delta))

    result = make_agent(tmp_path, [brightness, timer, cancel, mute, volume]).respond(text)
    assert effects == [expected] and result.tool_events[-1].ok


def test_existing_tool_use_prompts_remain_resolvable(tmp_path):
    import runpy
    from pathlib import Path

    from raul.core.routing import command_steps
    from raul.tools import build_registry

    cases = runpy.run_path(str(Path(__file__).resolve().parents[2] / "eval/tool_use_eval.py"))[
        "CASES"
    ]
    config = RaulConfig()
    config.paths.notes_dir = tmp_path / "notes"
    config.paths.data_dir = tmp_path
    registry = build_registry(config)
    for case in cases:
        if case["tool"] == "answer":
            assert command_steps(case["prompt"], registry) is None
            continue
        steps = command_steps(case["prompt"], registry)
        assert steps, case["prompt"]
        action, _ = steps[0]
        assert action.tool == case["tool"], case["prompt"]
        assert case["args"].items() <= action.args.items(), case["prompt"]


def test_preflight_rejects_later_numeric_bounds_before_any_effect(tmp_path):
    from raul.tools.system import brightness

    effects = []

    @tool("system.open_app")
    def open_app(name: str):
        effects.append(name)
        return "opened"

    agent = make_agent(tmp_path, [open_app, brightness])
    result = agent.respond("open editor then set brightness to 150 percent")
    assert not effects
    assert any(not event.ok for event in result.tool_events)


@pytest.mark.parametrize(
    "text", ["unmute", "unmute volume", "Unmute audio.", "please unmute the sound"]
)
def test_explicit_unmute_is_idempotent_and_needs_no_model(tmp_path, monkeypatch, text):
    from raul.tools import system

    calls = []
    monkeypatch.setattr(system, "_run", lambda command: calls.append(command) or "ok")
    agent = make_agent(tmp_path, [system.mute])
    for _ in range(2):
        result = agent.respond(text)
        assert result.tool_events[-1].ok
        assert result.text == "Audio unmuted."
    assert calls == [["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"]] * 2


def test_compound_unmute_is_not_swallowed_as_note_text(tmp_path, monkeypatch):
    from raul.tools import system

    calls = []

    @tool("notes.append")
    def append(text: str):
        calls.append(("note", text))
        return "saved"

    monkeypatch.setattr(
        system, "_run", lambda command: calls.append(("audio", command[-1])) or "ok"
    )
    result = make_agent(tmp_path, [append, system.mute]).respond(
        "Write down QA audio then unmute volume"
    )
    assert calls == [("note", "QA audio"), ("audio", "0")]
    assert result.tool_events[-1].ok
