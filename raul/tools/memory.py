"""Explicit owner memory tools backed by the encrypted private store."""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid

from ..memory.archive import ConversationArchive
from .registry import tool

_archive: ConversationArchive | None = None

_DIM = 64

_STOPWORDS = {
    "what",
    "which",
    "where",
    "when",
    "was",
    "were",
    "the",
    "is",
    "a",
    "an",
    "did",
    "we",
    "use",
    "how",
    "my",
    "i",
    "in",
    "to",
    "of",
    "on",
    "it",
    "for",
    "this",
    "that",
    "do",
    "does",
}


def configure(archive: ConversationArchive | None) -> None:
    global _archive
    _archive = archive


def _client() -> ConversationArchive:
    if _archive is None:
        raise RuntimeError("memory tools are not configured")
    return _archive


def _embed(text: str) -> list[float]:
    vector = [0.0] * _DIM
    for token in re.findall(r"\w+", text.casefold()):
        digest = hashlib.sha256(token.encode()).digest()
        vector[int.from_bytes(digest[:8], "big") % _DIM] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return [0.0] * _DIM
    return [value / norm for value in vector]


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(a * a for a in left)) or 1.0
    right_norm = math.sqrt(sum(b * b for b in right)) or 1.0
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


@tool("memory.remember", description="Save an explicit owner memory note.")
def remember(text: str) -> str:
    """Save an explicit owner memory that should persist across sessions."""
    archive = _client()
    for note in archive.private_notes():
        if note["text"] == text:
            return json.dumps({"note_id": None, "saved": False, "duplicate": True})
    note_id = archive.put_private_note(text)
    return json.dumps({"note_id": note_id, "saved": True})


@tool("memory.search", description="Search saved owner memories by keyword.")
def search(query: str, limit: int = 5) -> str:
    """Search saved owner memories by keyword."""
    archive = _client()
    words = {word for word in re.findall(r"\w+", query.casefold()) if word not in _STOPWORDS}
    if not words:
        raise RuntimeError("Supply search keywords")
    query_vector = _embed(query)
    scored = []
    for note in archive.private_notes(limit=max(1, int(limit)) * 10):
        score = _cosine(query_vector, _embed(note["text"]))
        if score > 0:
            scored.append((score, note))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    results = [
        {
            "note_id": note["note_id"],
            "text": note["text"],
            "created_at": note["created_at"],
            "score": score,
        }
        for score, note in scored[: max(1, int(limit))]
    ]
    return json.dumps({"matches": len(scored), "results": results})


@tool("memory.read", description="Read a saved owner memory by note id.")
def read(note_id: str) -> str:
    """Read a saved owner memory by its note id."""
    archive = _client()
    note = archive.private_note(note_id)
    if note is None:
        return json.dumps({"note_id": note_id, "found": False})
    return json.dumps({"note_id": note_id, "text": note["text"], "created_at": note["created_at"]})


_changes: dict[str, dict] = {}


@tool(
    "memory.prepare_change",
    description="Prepare an owner-approved change to a saved memory.",
)
def prepare_change(action: str, note_id: str, new_text: str) -> str:
    """Prepare a memory change; apply it after the owner approves the new content."""
    archive = _client()
    note = archive.private_note(note_id)
    if note is None:
        raise RuntimeError("Memory not found")
    change_id = uuid.uuid4().hex
    _changes[change_id] = {
        "action": action,
        "note_id": note_id,
        "from": note["text"],
        "to": new_text,
    }
    return json.dumps({"change_id": change_id, "action": action, "note_id": note_id})


@tool(
    "memory.apply_change",
    description="Apply a prepared owner-approved memory change.",
)
def apply_change(change_id: str) -> str:
    """Apply a previously prepared owner-approved memory change."""
    change = _changes.get(change_id)
    if change is None:
        return json.dumps({"change_id": change_id, "applied": False, "reason": "unknown_change"})
    archive = _client()
    if not archive.update_private_note(change["note_id"], change["to"]):
        return json.dumps({"change_id": change_id, "applied": False, "reason": "memory_changed"})
    return json.dumps(
        {
            "change_id": change_id,
            "applied": True,
            "note_id": change["note_id"],
            "to": change["to"],
        }
    )
