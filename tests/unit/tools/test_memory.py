from __future__ import annotations

import json

from raul.memory.archive import ConversationArchive
from raul.tools import memory


def _make_archive(tmp_path):
    archive = ConversationArchive(tmp_path / "archive.sqlite3")
    archive.setup("memory-passphrase")
    archive.unlock("memory-passphrase")
    memory.configure(archive)
    return archive


def test_memory_remember_saves_and_dedupes(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    first = json.loads(memory.remember("Prefer tea in the afternoon."))
    assert first["saved"] is True and first["note_id"]
    second = json.loads(memory.remember("Prefer tea in the afternoon."))
    assert second["saved"] is False and second["duplicate"] is True
    assert len(archive.private_notes()) == 1
    archive.close()
    memory.configure(None)


def test_memory_search_finds_saved_note(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    memory.remember("Remember the dentist appointment")
    result = json.loads(memory.search("dentist"))
    assert result["matches"] == 1
    assert result["results"][0]["text"] == "Remember the dentist appointment"
    archive.close()
    memory.configure(None)


def test_memory_read_unknown_note_is_not_found(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    assert json.loads(memory.read("missing-note"))["found"] is False
    archive.close()
    memory.configure(None)


def test_memory_prepare_and_apply_change(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    note_id = json.loads(memory.remember("Keep the car keys on the hook."))["note_id"]
    change_id = json.loads(
        memory.prepare_change("update", note_id, "Move the car keys to the drawer.")
    )["change_id"]
    result = json.loads(memory.apply_change(change_id))
    assert result["applied"] is True
    assert len(archive.private_notes()) == 1
    assert archive.private_notes()[0]["text"] == "Move the car keys to the drawer."
    archive.close()
    memory.configure(None)


def test_memory_apply_unknown_change_is_not_applied(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    result = json.loads(memory.apply_change("missing-change"))
    assert result["applied"] is False
    archive.close()
    memory.configure(None)
