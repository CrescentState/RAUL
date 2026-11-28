"""Optional memory extraction from archived sessions."""

from __future__ import annotations

import json

from ..memory.archive import ConversationArchive

_KEY = b"extraction_seen"
_enabled = True


def status() -> bool:
    return _enabled


def set_enabled(enabled: bool) -> None:
    global _enabled
    _enabled = enabled


def _seen(archive: ConversationArchive) -> set[str]:
    raw = archive._meta(_KEY)
    try:
        value = json.loads(raw or b"[]")
        return set(value) if isinstance(value, list) else set()
    except ValueError:
        return set()


def _mark(archive: ConversationArchive, session_id: str) -> None:
    seen = _seen(archive)
    seen.add(session_id)
    archive._set_meta(_KEY, json.dumps(sorted(seen)).encode())


def candidate_facts(archive: ConversationArchive, *, backfill: bool = False) -> list[dict]:
    facts = []
    for session_id in archive.sessions():
        if session_id in _seen(archive) and not backfill:
            continue
        for turn in archive.turns(session_id):
            if turn.get("kind") not in {"user_request", "answer"}:
                continue
            text = turn.get("data", {}).get("text") or ""
            if text.strip():
                facts.append({"session_id": session_id, "kind": turn.get("kind"), "text": text})
        if not backfill:
            _mark(archive, session_id)
    return facts
