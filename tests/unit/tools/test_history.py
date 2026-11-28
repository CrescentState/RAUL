from __future__ import annotations

import json
from pathlib import Path

import pytest

from raul.memory.archive import ConversationArchive
from raul.tools import history
from raul.tools.registry import ToolError, ToolRegistry


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(history.search)
    registry.register(history.read)
    return registry


@pytest.fixture
def archive(tmp_path: Path) -> ConversationArchive:
    archive = ConversationArchive(tmp_path / "archive.sqlite3")
    archive.setup("passphrase-123")
    archive.commit_user_request("sess-1", "please open the browser and close the youtube tab")
    archive.commit_answer("sess-1", "Opening it now.")
    archive.commit_user_request("sess-2", "what time is it")
    return archive


def test_history_search_returns_bounded_excerpts(archive: ConversationArchive) -> None:
    history.configure(archive)
    try:
        registry = _registry()
        result = json.loads(registry.call("history.search", {"query": "browser", "limit": 10}))
        assert result["matches"] >= 1
        assert result["results"][0]["session_id"] == "sess-1"
    finally:
        history.configure(None)


def test_history_search_no_match_returns_empty(archive: ConversationArchive) -> None:
    history.configure(archive)
    try:
        registry = _registry()
        result = json.loads(
            registry.call("history.search", {"query": "zzzz-no-match", "limit": 10})
        )
        assert result["matches"] == 0
        assert result["results"] == []
    finally:
        history.configure(None)


def test_history_read_requires_session() -> None:
    history.configure(None)
    registry = _registry()
    with pytest.raises(ToolError):
        registry.call("history.read", {"session_id": "", "limit": 5})


def test_history_read_returns_session_turns(archive: ConversationArchive) -> None:
    history.configure(archive)
    try:
        registry = _registry()
        result = json.loads(registry.call("history.read", {"session_id": "sess-1", "limit": 20}))
        assert result["session_id"] == "sess-1"
        assert result["turns"][0]["kind"] == "user_request"
    finally:
        history.configure(None)


def test_history_tools_are_safe_tier() -> None:
    history.configure(None)
    registry = _registry()
    assert registry.get("history.search").tier.value == "safe"
    assert registry.get("history.read").tier.value == "safe"
