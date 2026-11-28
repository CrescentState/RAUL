from __future__ import annotations

import pytest
from cryptography.exceptions import InvalidTag

from raul.memory.archive import ArchiveError, ConversationArchive


def _make_archive(tmp_path) -> ConversationArchive:
    archive = ConversationArchive(
        tmp_path / "archive.sqlite3",
        passphrase=lambda: "correct horse battery staple",
    )
    archive.setup("correct horse battery staple")
    return archive


def test_archive_round_trip_survives_restart(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    archive.commit_user_request("sess-1", "please open the browser")
    archive.commit_answer("sess-1", "Opening it now, Sir.")
    archive.close()

    reopened = ConversationArchive(
        tmp_path / "archive.sqlite3",
        passphrase=lambda: "correct horse battery staple",
    )
    reopened.unlock("correct horse battery staple")
    turns = reopened.turns("sess-1")
    assert len(turns) == 2
    assert turns[0]["kind"] == "user_request"
    assert turns[0]["data"]["text"] == "please open the browser"
    assert turns[1]["kind"] == "answer"
    assert turns[1]["data"]["text"] == "Opening it now, Sir."
    reopened.close()


def test_wrong_passphrase_fails(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    archive.close()

    reopened = ConversationArchive(
        tmp_path / "archive.sqlite3",
        passphrase=lambda: "wrong passphrase",
    )
    with pytest.raises(ArchiveError):
        reopened.unlock("wrong passphrase")


def test_tampered_ciphertext_fails(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    record_id = archive.commit_user_request("sess-2", "hello")
    archive.close()

    reopened = ConversationArchive(
        tmp_path / "archive.sqlite3",
        passphrase=lambda: "correct horse battery staple",
    )
    reopened.unlock("correct horse battery staple")
    row = reopened._conn.execute("SELECT payload FROM archive_records").fetchone()
    blob = bytearray(bytes(row[0]))
    blob[-1] ^= 0xFF
    reopened._conn.execute(
        "UPDATE archive_records SET payload = ? WHERE record_id = ?", (bytes(blob), record_id)
    )
    reopened._conn.commit()
    with pytest.raises(InvalidTag):
        reopened.turns("sess-2")
    reopened.close()


def test_stored_payload_is_encrypted_not_plaintext(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    archive.commit_user_request("sess-3", "do not store plaintext")
    row = archive._conn.execute("SELECT payload FROM archive_records").fetchone()
    blob = bytes(row[0])
    assert b"do not store plaintext" not in blob
    assert len(blob) > 0
    archive.close()


def test_fresh_nonce_per_write(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    first = archive.commit_user_request("sess-4", "first")
    second = archive.commit_user_request("sess-4", "second")
    first_blob = archive._conn.execute(
        "SELECT payload FROM archive_records WHERE record_id = ?", (first,)
    ).fetchone()[0]
    second_blob = archive._conn.execute(
        "SELECT payload FROM archive_records WHERE record_id = ?", (second,)
    ).fetchone()[0]
    assert bytes(first_blob) != bytes(second_blob)
    archive.close()


def test_tool_journal_before_and_after(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    record_id = archive.begin_tool("sess-5", "system.open_app", {"name": "browser"})
    outcome = archive._conn.execute(
        "SELECT outcome FROM archive_records WHERE record_id = ?", (record_id,)
    ).fetchone()[0]
    assert outcome == "pending"
    archive.complete_tool(record_id, {"approved": True, "ok": True, "result": "Launched browser."})
    outcome = archive._conn.execute(
        "SELECT outcome FROM archive_records WHERE record_id = ?", (record_id,)
    ).fetchone()[0]
    assert outcome == "completed"
    assert archive.turns("sess-5")[0]["outcome"]["ok"] is True
    archive.close()


def test_unresolved_tool_after_crash_is_unknown(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    record_id = archive.begin_tool("sess-6", "system.open_app", {"name": "browser"})
    archive.close()
    reopened = ConversationArchive(
        tmp_path / "archive.sqlite3",
        passphrase=lambda: "correct horse battery staple",
    )
    reopened.unlock("correct horse battery staple")
    outcome = reopened._conn.execute(
        "SELECT outcome FROM archive_records WHERE record_id = ?", (record_id,)
    ).fetchone()[0]
    assert outcome == "unknown"
    reopened.close()


def test_private_note_round_trip_is_encrypted(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    note_id = archive.put_private_note("Private dentist note")
    notes = archive.private_notes()
    assert notes[0]["note_id"] == note_id
    assert notes[0]["text"] == "Private dentist note"
    row = archive._conn.execute("SELECT note FROM private_notes").fetchone()
    assert b"Private dentist note" not in bytes(row[0])
    assert archive.private_stats() == {"notes": 1}
    archive.close()


def test_private_note_survives_unlock_restart(tmp_path) -> None:
    archive = _make_archive(tmp_path)
    archive.put_private_note("Remember the passport renewal")
    archive.close()

    reopened = ConversationArchive(
        tmp_path / "archive.sqlite3",
        passphrase=lambda: "correct horse battery staple",
    )
    reopened.unlock("correct horse battery staple")
    assert reopened.private_notes()[0]["text"] == "Remember the passport renewal"
    reopened.close()


def test_private_note_requires_unlock(tmp_path) -> None:
    archive = ConversationArchive(tmp_path / "archive.sqlite3")
    with pytest.raises(ArchiveError):
        archive.put_private_note("no key")


def test_migrate_private_notes_moves_plaintext_source(tmp_path) -> None:
    notes = tmp_path / "notes.md"
    notes.write_text(
        "- 2026-11-25 10:00 Dentist tomorrow.\n- 2026-11-25 10:05 Tea at four.\n",
        encoding="utf-8",
    )
    archive = _make_archive(tmp_path)
    result = archive.migrate_private_notes(notes)
    assert result["migrated"] is True
    assert result["skipped"] is False
    assert result["stored"] == 2
    assert archive.private_notes()[0]["text"].endswith("Tea at four.")
    assert not notes.exists()
    archive.close()


def test_migrate_private_notes_skips_when_already_migrated(tmp_path) -> None:
    notes = tmp_path / "notes.md"
    notes.write_text("- 2026-11-25 10:00 Dentist tomorrow.\n", encoding="utf-8")
    archive = _make_archive(tmp_path)
    assert archive.migrate_private_notes(notes)["migrated"] is True
    assert archive.migrate_private_notes(notes)["skipped"] is True
    assert len(archive.private_notes()) == 1
    archive.close()


def test_migrate_private_notes_keeps_source_on_request(tmp_path) -> None:
    notes = tmp_path / "notes.md"
    notes.write_text("- 2026-11-25 10:00 Dentist tomorrow.\n", encoding="utf-8")
    archive = _make_archive(tmp_path)
    result = archive.migrate_private_notes(notes, keep_source=True)
    assert result["migrated"] is True
    assert notes.is_file()
    assert len(archive.private_notes()) == 1
    archive.close()
