"""Note taking tools, restricted to the configured notes directory."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..safety.paths import PathGuard
from .registry import tool

_notes_dir: Path | None = None


def configure(notes_dir: Path) -> None:
    global _notes_dir
    _notes_dir = Path(notes_dir).expanduser().resolve()
    _notes_dir.mkdir(parents=True, exist_ok=True)


def _notes_file() -> Path:
    if _notes_dir is None:
        raise RuntimeError("notes tools are not configured")
    return PathGuard([_notes_dir]).resolve("notes.md")


@tool(
    "notes.append",
    description="Append a note to the owner's notes file. There is no delete or clear tool.",
)
def append(text: str) -> str:
    """Append a timestamped note."""
    path = _notes_file()
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"- {stamp} {text}\n")
    return f"Note saved to {path.name}."


@tool("notes.read", description="Read the most recent notes.", writes=False)
def read(limit: int = 10) -> str:
    """Return the most recent notes."""
    path = _notes_file()
    if not path.is_file():
        return "No notes yet."
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return "No notes yet."
    return "\n".join(lines[-max(1, limit) :])
