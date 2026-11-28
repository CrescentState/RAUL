"""Path allow-list guard."""

from __future__ import annotations

from pathlib import Path


class PathNotAllowed(ValueError):
    """Raised when a path resolves outside the allowed directories."""


class PathGuard:
    """Resolves paths and refuses anything outside a set of roots.

    Resolution follows symlinks, so symlink escapes are rejected as well.
    """

    def __init__(self, allowed_dirs: list[Path]) -> None:
        self.roots = [Path(directory).expanduser().resolve() for directory in allowed_dirs]

    def resolve(self, raw: str | Path, *, must_exist: bool = False) -> Path:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            if not self.roots:
                raise PathNotAllowed("no allowed directories configured")
            candidate = self.roots[0] / candidate

        resolved = candidate.resolve(strict=must_exist)
        for root in self.roots:
            if resolved == root or root in resolved.parents:
                return resolved
        raise PathNotAllowed(f"{resolved} is outside allowed directories {self.roots}")

    def is_allowed(self, raw: str | Path) -> bool:
        try:
            self.resolve(raw)
        except PathNotAllowed:
            return False
        return True
