"""System control tools with fixed, argument-list shell-outs."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Annotated

from pydantic import Field

from ..safety.permissions import Tier
from .registry import ToolError, tool

_apps: dict[str, str] = {}
_BRAVE_BINARIES: tuple[Path, ...] = (
    Path("/opt/brave.com/brave/brave"),
    Path("/usr/bin/brave-browser-stable"),
)
_BROWSER_DESKTOPS = {
    "brave": {"com.brave.Browser.desktop", "brave-browser.desktop"},
    "chrome": {"google-chrome.desktop", "google-chrome-stable.desktop"},
    "google-chrome": {"google-chrome.desktop", "google-chrome-stable.desktop"},
}

_DESKTOP_DIRS = (
    Path.home() / ".local/share/applications",
    Path("/usr/local/share/applications"),
    Path("/usr/share/applications"),
)


def configure(
    apps: dict[str, str] | None = None,
    browser_profile_dir: Path | None = None,
) -> None:
    global _apps
    _apps = {name.lower(): desktop for name, desktop in (apps or {}).items()}


def resolve_desktop_file(
    desktop_id: str,
    search_dirs: tuple[Path, ...] | None = None,
) -> Path | None:
    candidate = Path(desktop_id).expanduser()
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    name = desktop_id if desktop_id.endswith(".desktop") else f"{desktop_id}.desktop"
    for directory in search_dirs or _DESKTOP_DIRS:
        path = Path(directory) / name
        if path.is_file():
            return path
    return None


def _resolve_brave_binary() -> Path:
    for candidate in _BRAVE_BINARIES:
        if candidate.is_file():
            return candidate
    raise ToolError(
        f"Brave browser binary not found at {', '.join(str(path) for path in _BRAVE_BINARIES)}."
    )


def _launch_browser(name: str, binary: Path | None = None) -> str:
    binary = binary or _resolve_brave_binary()
    cmd = [
        str(binary),
        "--new-window",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
    return f"Requested a new {name} window in the default profile."


def _run(cmd: list[str], timeout: float = 10.0) -> str:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ToolError(f"{cmd[0]} is not installed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ToolError(f"{cmd[0]} timed out.") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise ToolError(f"{cmd[0]} failed: {detail or 'unknown error'}")
    return (proc.stdout or proc.stderr).strip() or "ok"


@tool("system.volume", description="Change output volume by a percentage delta, e.g. 10 or -10.")
def volume(delta: Annotated[int, Field(ge=-100, le=100)]) -> str:
    """Adjust the default audio sink volume."""
    if not -100 <= delta <= 100:
        raise ValueError("delta must be between -100 and 100")
    sign = "+" if delta >= 0 else "-"
    return _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{abs(delta)}%{sign}"])


@tool("system.mute", description="Set audio muted=true or unmuted=false; omit muted to toggle.")
def mute(muted: bool | None = None) -> str:
    """Set a specific mute state, retaining explicit toggle compatibility."""
    state = "toggle" if muted is None else "1" if muted else "0"
    _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", state])
    return "Audio mute toggled." if muted is None else "Audio muted." if muted else "Audio unmuted."


def _current_brightness() -> int:
    for path in sorted(Path("/sys/class/backlight").glob("*/brightness")):
        try:
            value = int(path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if value >= 0:
            return value
    raise ToolError("Unable to read the current screen brightness.")


@tool(
    "system.brightness",
    description="Set or adjust screen brightness by a percentage between 0 and 100.",
)
def brightness(
    percent: Annotated[int, Field(ge=0, le=100)] = 0,
    delta: Annotated[int, Field(ge=-100, le=100)] = 0,
) -> str:
    """Set display brightness."""
    if delta:
        if not -100 <= delta <= 100:
            raise ValueError("delta must be between -100 and 100")
        percent = max(0, min(100, _current_brightness() + delta))
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    try:
        return _run(["brightnessctl", "set", f"{percent}%"])
    except ToolError as exc:
        if "permission denied" in str(exc).lower():
            raise ToolError(
                "brightnessctl could not write to the backlight (permission denied). "
                "The login session needs the 'video' group; log out and back in."
            ) from exc
        raise


def _app_target(name: str):
    desktop_id = _apps.get(name.lower())
    if desktop_id is None:
        candidates = _BROWSER_DESKTOPS.get(name.lower(), set())
        desktop_id = next(
            (desktop for desktop in _apps.values() if Path(desktop).name in candidates), None
        )
    if desktop_id is None:
        allowed = ", ".join(sorted(_apps)) or "none"
        raise ToolError(f"'{name}' is not in the allowed applications: {allowed}.")
    path = resolve_desktop_file(desktop_id)
    if path is None:
        raise ToolError(
            f"'{name}' is configured as {desktop_id}, but no matching .desktop file is installed."
        )
    binary = None
    if "brave" in desktop_id.lower():
        binary = _resolve_brave_binary()
    elif Path(desktop_id).name in _BROWSER_DESKTOPS["chrome"]:
        executable = shutil.which("google-chrome") or shutil.which("google-chrome-stable")
        if executable is None:
            raise ToolError("Chrome executable is not installed.")
        binary = Path(executable)
    return path, binary


def validate_open_app(name: str) -> None:
    _app_target(name)


@tool(
    "system.open_app",
    tier=Tier.CONFIRM,
    validator=validate_open_app,
    description="Open an allow-listed application by its explicitly requested name.",
)
def open_app(name: str) -> str:
    """Launch an allow-listed desktop application."""
    path, binary = _app_target(name)
    if binary:
        return _launch_browser(name, binary)
    _run(["gio", "launch", str(path)])
    return f"Launched {name}."


@tool(
    "system.browser.close",
    tier=Tier.BLOCKED,
    description="Disabled legacy closer. Use browser.prepare_close and browser.close.",
)
def close_browser(window_id: str) -> str:
    """Retained for old callers; cannot perform closures."""
    raise ToolError("Legacy browser closer disabled. Use browser.prepare_close and browser.close.")
