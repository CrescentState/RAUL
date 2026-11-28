from __future__ import annotations

from raul.memory.archive import ConversationArchive
from raul.memory.extraction import candidate_facts, set_enabled, status


def test_extraction_status_defaults_enabled() -> None:
    assert status() is True


def test_extraction_candidate_facts_collect_owner_statements(tmp_path) -> None:
    archive = ConversationArchive(tmp_path / "archive.sqlite3")
    archive.setup("extraction-passphrase")
    archive.unlock("extraction-passphrase")
    archive.commit_user_request("sess-x", "Remember that I prefer tea in the afternoon.")
    archive.commit_answer("sess-x", "Noted, Sir.")
    archive.close()

    reopened = ConversationArchive(tmp_path / "archive.sqlite3")
    reopened.unlock("extraction-passphrase")
    facts = candidate_facts(reopened)
    assert len(facts) == 2
    assert facts[0]["session_id"] == "sess-x"
    assert facts[0]["kind"] == "user_request"
    assert "tea" in facts[0]["text"]
    reopened.close()


def test_extraction_backfill_returns_all_sessions(tmp_path) -> None:
    archive = ConversationArchive(tmp_path / "archive.sqlite3")
    archive.setup("extraction-passphrase")
    archive.unlock("extraction-passphrase")
    archive.commit_user_request("sess-y", "Open the editor please.")
    archive.close()

    reopened = ConversationArchive(tmp_path / "archive.sqlite3")
    reopened.unlock("extraction-passphrase")
    assert len(candidate_facts(reopened, backfill=True)) == 1
    reopened.close()


def test_extraction_disable_opt_out(tmp_path) -> None:
    set_enabled(False)
    try:
        assert status() is False
    finally:
        set_enabled(True)
