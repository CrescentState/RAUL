from __future__ import annotations

import pytest

from raul.core.actions import Action, ActionParseError, parse_action


def test_parse_tool_action() -> None:
    action = parse_action('{"action": "tool", "tool": "clock.now", "args": {}}')
    assert action.action == "tool"
    assert action.tool == "clock.now"
    assert action.args == {}


def test_parse_answer_normalises() -> None:
    action = parse_action('{"action": "answer", "tool": "junk", "args": {"x": 1}}')
    assert action.action == "answer"
    assert action.tool == ""
    assert action.args == {}


def test_parse_fenced_json() -> None:
    content = '```json\n{"action": "answer", "tool": "", "args": {}}\n```'
    assert parse_action(content).action == "answer"


def test_parse_json_with_surrounding_text() -> None:
    content = 'Sure. {"action": "tool", "tool": "notes.read", "args": {}} done'
    assert parse_action(content).tool == "notes.read"


def test_missing_json_raises() -> None:
    with pytest.raises(ActionParseError):
        parse_action("no json here")


def test_tool_without_name_raises() -> None:
    with pytest.raises(ActionParseError):
        parse_action('{"action": "tool", "tool": "", "args": {}}')


def test_action_requires_valid_action() -> None:
    with pytest.raises(ActionParseError):
        parse_action('{"action": "dance", "tool": "", "args": {}}')


def test_action_model_rejects_unknown_action() -> None:
    with pytest.raises(ValueError):
        Action(action="nope", tool="", args={})
