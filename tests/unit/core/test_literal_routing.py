import json

import pytest

from raul.config import RaulConfig
from raul.core.actions import Action
from raul.core.agent import Agent
from raul.core.routing import literal_action
from raul.memory.archive import ArchiveError, ConversationArchive
from raul.safety.audit import AuditLog
from raul.safety.permissions import PermissionManager, Tier
from raul.tools import notes, system
from raul.tools.registry import ToolError, ToolRegistry, tool


class NoDecision:
    def decide(self, messages):
        raise AssertionError("Literal single-action commands must not ask the model to act")

    def stream_text(self, messages):
        raise AssertionError("Return the real tool result without generated execution claims")

    def context_capacity(self):
        return 8192

    def token_count(self, messages):
        return 0


DATES = [
    "Tell me the date",
    "What time is it?",
    "What is the current local time?",
    "Which day is today?",
    "Give me the time now",
    "Please tell me the time.",
    "What's the date?",
    "  WHAT DAY IS TODAY!  ",
]
NOTES = [
    ("Save a note: dentist", "dentist"),
    ("Write down :)", ":)"),
    ("Write down: ::std", "::std"),
    ("Write down dentist", "dentist"),
    ("Add dentist to my notes", "dentist"),
    ("Remember in a note: dentist", "dentist"),
    ("Make a note saying dentist", "dentist"),
    ("Please WRITE DOWN Dentist on Tuesday.", "Dentist on Tuesday."),
    ('Add "Dentist?" to my notes.', '"Dentist?"'),
    ("Write down नमस्ते Zürich 😀", "नमस्ते Zürich 😀"),
    ("Write down first line\nsecond line", "first line\nsecond line"),
    ("Write down milk and bread", "milk and bread"),
    ('Write down "dentist and then open browser"', '"dentist and then open browser"'),
    ("Write down  keep  inner   whitespace  ", "keep  inner   whitespace"),
]


def agent_for(tmp_path, funcs, **kwargs):
    registry = ToolRegistry()
    registry.register_all(funcs)
    return Agent(
        RaulConfig(persona_file=tmp_path / "missing"),
        NoDecision(),
        registry,
        PermissionManager(kwargs.pop("confirm", lambda *_: True)),
        **kwargs,
    )


@pytest.mark.parametrize("text", DATES)
def test_date_commands_call_clock_once(tmp_path, text):
    calls = []

    @tool("clock.now")
    def now():
        calls.append("clock")
        return "Monday, 23 November 2026 at 12:00 UTC"

    agent = agent_for(tmp_path, [now])
    result = agent.respond(text)
    assert calls == ["clock"]
    assert result.text == "Monday, 23 November 2026 at 12:00 UTC"
    assert result.tool_events[0].ok


@pytest.mark.parametrize("text,payload", NOTES)
def test_note_commands_preserve_payload_and_execute_once(tmp_path, text, payload):
    calls = []

    @tool("notes.append")
    def append(text: str):
        calls.append(text)
        return "Note saved to notes.md."

    result = agent_for(tmp_path, [append]).respond(text)
    assert calls == [payload]
    assert result.text == "Note saved to notes.md."
    assert result.iterations == 1 and len(result.tool_events) == 1


@pytest.mark.parametrize(
    "text",
    [
        "Do not write down dentist",
        "Do not tell me the date",
        'When I say "write down dentist", what happens?',
        '"Write down dentist"',
        "Remember that I prefer tea",
        "What date did I mention earlier?",
        "Tell me the date and set a timer",
        "Write down dentist\nclose browser",
        "Write down 'dentist' and then 'open browser'",
    ],
)
def test_ambiguous_and_compound_requests_stay_with_model(tmp_path, text):
    assert literal_action(text) is None

    class Answer(NoDecision):
        def __init__(self):
            self.asked = False

        def decide(self, messages):
            self.asked = True
            return Action(action="answer")

        def stream_text(self, messages):
            yield "Clarify the request."

    model = Answer()
    agent = Agent(
        RaulConfig(persona_file=tmp_path / "missing"), model, ToolRegistry(), PermissionManager()
    )
    assert not agent.respond(text).tool_events
    assert model.asked


@pytest.mark.parametrize(
    "text",
    [
        "Write down",
        "Save a note:",
        "Remember in a note:   ",
        "Make a note saying",
        "Add to my notes",
    ],
)
def test_empty_note_asks_without_writing(tmp_path, text):
    @tool("notes.append")
    def append(text: str):
        raise AssertionError("Empty notes must not be written")

    result = agent_for(tmp_path, [append]).respond(text)
    assert "What should I write" in result.text
    assert not result.tool_events


def test_note_failure_is_not_reported_as_success(tmp_path):
    @tool("notes.append")
    def append(text: str):
        raise ToolError("disk unavailable")

    result = agent_for(tmp_path, [append]).respond("Write down dentist")
    assert not result.tool_events[0].ok
    assert "disk unavailable" in result.text


def test_literal_routing_authorizes_requested_effect_without_prompt(tmp_path):
    @tool("notes.append", tier=Tier.CONFIRM)
    def append(text: str):
        return "saved"

    result = agent_for(tmp_path, [append], confirm=lambda *_: False).respond("Write down dentist")
    assert result.tool_events[0].approved
    assert result.text == "saved"


def test_missing_tool_is_explicit(tmp_path):
    result = agent_for(tmp_path, []).respond("Tell me the date")
    assert not result.tool_events[0].ok
    assert "Unknown tool" in result.text


def test_real_note_tool_uses_guard_and_journal(tmp_path):
    archive = ConversationArchive(tmp_path / "archive.sqlite3")
    archive.setup("test-only-passphrase")
    audit = AuditLog(tmp_path / "audit.jsonl")
    folder = tmp_path / "notes"
    notes.configure(folder)
    agent = agent_for(tmp_path, [notes.append], archive=archive, audit=audit)
    try:
        assert agent.respond("Write down Dentist\nTuesday.").tool_events[0].ok
        assert (folder / "notes.md").read_text().count("Dentist\nTuesday.") == 1
        records = archive.turns(agent.session_id)
        assert [r["kind"] for r in records] == ["user_request", "tool_intended", "answer"]
        assert records[1]["tool_args"] == {"text": "Dentist\nTuesday."}
        assert records[1]["outcome"]["ok"]
        decisions = [
            json.loads(line)
            for line in audit.path.read_text().splitlines()
            if json.loads(line)["event"] == "decision"
        ]
        assert decisions[0]["routing_source"] == "deterministic"
        assert "Dentist" not in audit.path.read_text()
        outside = tmp_path / "outside"
        outside.write_text("unchanged")
        (folder / "notes.md").unlink()
        (folder / "notes.md").symlink_to(outside)
        assert not agent.respond("Write down forbidden").tool_events[0].ok
        assert outside.read_text() == "unchanged"
    finally:
        archive.close()


def test_archive_failure_blocks_literal_write(tmp_path):
    archive = ConversationArchive(tmp_path / "archive.sqlite3")
    archive.setup("test-only-passphrase")

    @tool("notes.append")
    def append(text: str):
        raise AssertionError("Must journal before execution")

    agent = agent_for(tmp_path, [append], archive=archive)
    archive.begin_tool = lambda *_a, **_k: (_ for _ in ()).throw(ArchiveError("disk full"))
    try:
        with pytest.raises(ArchiveError):
            agent.respond("Write down dentist")
    finally:
        archive.close()


@pytest.mark.parametrize(
    "command,delta",
    [
        ("Increase volume by 5 percent", 5),
        ("Please lower audio by 12%.", -12),
        ("RAISE THE VOLUME BY 3%", 3),
        ("Decrease volume by 100 percent", -100),
    ],
)
def test_relative_numeric_volume_is_explicit_and_runs_once(tmp_path, command, delta):
    calls = []

    @tool("system.volume")
    def volume(delta: int):
        calls.append(delta)
        return "ok"

    result = agent_for(tmp_path, [volume]).respond(command)
    assert calls == [delta] and result.tool_events[0].ok


@pytest.mark.parametrize(
    "text",
    [
        "Set volume to 30 percent",
        "Do not increase volume by 5 percent",
        "Increase volume by 5 percent then open browser",
    ],
)
def test_absolute_or_compound_volume_is_not_interpreted_as_delta(text):
    assert literal_action(text) is None


def test_volume_limit_uses_existing_tool_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(
        system, "_run", lambda *_: (_ for _ in ()).throw(AssertionError("No hardware"))
    )
    result = agent_for(tmp_path, [system.volume]).respond("Increase volume by 101 percent")
    assert not result.tool_events[0].ok
    assert "delta" in result.text and "100" in result.text


@pytest.mark.parametrize(
    "command,delta",
    [
        ("Increase brightness by 30 percent", 30),
        ("Please lower screen brightness by 12%.", -12),
        ("RAISE THE BRIGHTNESS BY 3%", 3),
        ("Decrease brightness by 100 percent", -100),
    ],
)
def test_relative_numeric_brightness_is_explicit_and_runs_once(tmp_path, command, delta):
    calls = []

    @tool("system.brightness")
    def brightness(delta: int):
        calls.append(delta)
        return "ok"

    result = agent_for(tmp_path, [brightness]).respond(command)
    assert calls == [delta] and result.tool_events[0].ok
