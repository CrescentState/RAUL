from __future__ import annotations

from pathlib import Path

import pytest

from raul.safety.paths import PathGuard, PathNotAllowed


def test_inside_root_allowed(tmp_path: Path) -> None:
    guard = PathGuard([tmp_path])
    target = tmp_path / "notes.md"
    assert guard.resolve(target) == target.resolve()
    assert guard.resolve("notes.md") == (tmp_path / "notes.md").resolve()


def test_outside_root_rejected(tmp_path: Path) -> None:
    guard = PathGuard([tmp_path / "allowed"])
    (tmp_path / "allowed").mkdir()
    with pytest.raises(PathNotAllowed):
        guard.resolve(tmp_path / "secret.txt")


def test_parent_traversal_rejected(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    guard = PathGuard([allowed])
    with pytest.raises(PathNotAllowed):
        guard.resolve(allowed / ".." / "secret.txt")


def test_symlink_escape_rejected(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = allowed / "link"
    link.symlink_to(outside, target_is_directory=True)
    guard = PathGuard([allowed])
    with pytest.raises(PathNotAllowed):
        guard.resolve(link / "secret.txt")


def test_is_allowed(tmp_path: Path) -> None:
    guard = PathGuard([tmp_path / "allowed"])
    (tmp_path / "allowed").mkdir()
    assert guard.is_allowed(tmp_path / "allowed" / "x")
    assert not guard.is_allowed(tmp_path / "other")
