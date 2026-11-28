from __future__ import annotations

from pathlib import Path

import pytest

from raul.safety.permissions import Tier
from raul.tools import clock, notes, system, timers
from raul.tools.registry import ToolError, ToolRegistry


def build_registry(*funcs) -> ToolRegistry:
    registry = ToolRegistry()
    for func in funcs:
        registry.register(func)
    return registry


def test_clock_returns_text() -> None:
    registry = build_registry(clock.now)
    assert isinstance(registry.call("clock.now", {}), str)


def test_notes_append_and_read(tmp_path: Path) -> None:
    notes.configure(tmp_path)
    registry = build_registry(notes.append, notes.read)
    registry.call("notes.append", {"text": "buy milk"})
    registry.call("notes.append", {"text": "call dentist"})
    contents = registry.call("notes.read", {"limit": 1})
    assert "call dentist" in contents
    assert "buy milk" not in contents


def test_notes_empty(tmp_path: Path) -> None:
    notes.configure(tmp_path)
    registry = build_registry(notes.read)
    assert "No notes" in registry.call("notes.read", {})


def test_timers_set_list_cancel() -> None:
    registry = build_registry(timers.set_timer, timers.list_timers, timers.cancel)
    message = registry.call("timers.set", {"seconds": 60, "label": "tea"})
    timer_id = message.split()[1]
    assert timer_id in registry.call("timers.list", {})
    assert "Cancelled" in registry.call("timers.cancel", {"timer_id": timer_id})


def test_timers_reject_non_positive() -> None:
    registry = build_registry(timers.set_timer)
    with pytest.raises(ToolError):
        registry.call("timers.set", {"seconds": 0})


def test_volume_range_validated() -> None:
    registry = build_registry(system.volume)
    with pytest.raises(ToolError):
        registry.call("system.volume", {"delta": 200})


def test_brightness_range_validated() -> None:
    registry = build_registry(system.brightness)
    with pytest.raises(ToolError):
        registry.call("system.brightness", {"percent": 101})


def test_open_app_rejects_unknown() -> None:
    system.configure({"browser": "google-chrome.desktop"})
    registry = build_registry(system.open_app)
    with pytest.raises(ToolError, match="not in the allowed applications"):
        registry.call("system.open_app", {"name": "notepad"})


def test_open_app_missing_desktop_file() -> None:
    system.configure({"browser": "definitely-not-installed.desktop"})
    registry = build_registry(system.open_app)
    with pytest.raises(ToolError, match="no matching .desktop file"):
        registry.call("system.open_app", {"name": "browser"})


def test_open_app_browser_alias_brave(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(system, "resolve_desktop_file", lambda _: tmp_path / "brave.desktop")
    monkeypatch.setattr(system, "_BRAVE_BINARIES", (tmp_path / "brave",))
    (tmp_path / "brave").write_text("", encoding="utf-8")
    system.configure(
        {"browser": "com.brave.Browser.desktop"},
        browser_profile_dir=tmp_path / "brave-raul",
    )
    launched: list[list[str]] = []

    class FakePopen:
        def __init__(self, cmd: list[str], **_kwargs: object) -> None:
            launched.append(cmd)

    monkeypatch.setattr(system.subprocess, "Popen", FakePopen)
    registry = build_registry(system.open_app)
    result = registry.call("system.open_app", {"name": "brave"})
    assert "Requested a new" in result
    assert "--new-window" in launched[0]
    assert not any(arg.startswith("--user-data-dir") for arg in launched[0])


def test_open_app_browser_requests_new_default_profile_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(system, "resolve_desktop_file", lambda _: tmp_path / "brave.desktop")
    monkeypatch.setattr(system, "_BRAVE_BINARIES", (tmp_path / "brave",))
    (tmp_path / "brave").write_text("", encoding="utf-8")
    system.configure(
        {"browser": "com.brave.Browser.desktop"},
        browser_profile_dir=tmp_path / "brave-raul",
    )
    launched: list[list[str]] = []

    class FakePopen:
        def __init__(self, cmd: list[str], **_kwargs: object) -> None:
            launched.append(cmd)

    monkeypatch.setattr(system.subprocess, "Popen", FakePopen)
    registry = build_registry(system.open_app)
    result = registry.call("system.open_app", {"name": "browser"})
    assert "Requested a new browser" in result
    assert "--new-window" in launched[0]
    assert not any(arg.startswith("--user-data-dir") for arg in launched[0])


def test_open_app_browser_missing_binary(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(system, "resolve_desktop_file", lambda _: tmp_path / "brave.desktop")
    monkeypatch.setattr(system, "_BRAVE_BINARIES", (tmp_path / "missing-brave",))
    system.configure({"browser": "com.brave.Browser.desktop"})
    registry = build_registry(system.open_app)
    with pytest.raises(ToolError, match="Brave"):
        registry.call("system.open_app", {"name": "browser"})


def test_resolve_desktop_file(tmp_path: Path) -> None:
    desktop = tmp_path / "test-app.desktop"
    desktop.write_text("[Desktop Entry]\nName=Test\nExec=true\n", encoding="utf-8")
    assert system.resolve_desktop_file("test-app.desktop", (tmp_path,)) == desktop
    assert system.resolve_desktop_file("test-app", (tmp_path,)) == desktop
    assert system.resolve_desktop_file("missing.desktop", (tmp_path,)) is None


def test_open_app_is_confirm_tier() -> None:
    registry = build_registry(system.open_app)
    assert registry.get("system.open_app").tier is Tier.CONFIRM


def test_run_missing_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*_args, **_kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(system.subprocess, "run", fake_run)
    with pytest.raises(ToolError, match="not installed"):
        system._run(["does-not-exist"])


def test_run_nonzero_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    class Result:
        returncode = 1
        stdout = ""
        stderr = "boom"

    monkeypatch.setattr(system.subprocess, "run", lambda *_a, **_k: Result())
    with pytest.raises(ToolError, match="boom"):
        system._run(["false"])


def test_brightness_permission_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    class Result:
        returncode = 1
        stdout = ""
        stderr = "Permission denied"

    monkeypatch.setattr(system.subprocess, "run", lambda *_a, **_k: Result())
    registry = build_registry(system.brightness)
    with pytest.raises(ToolError, match="video"):
        registry.call("system.brightness", {"percent": 40})


@pytest.mark.parametrize(
    "muted,flag,message",
    [
        (True, "1", "Audio muted."),
        (False, "0", "Audio unmuted."),
        (None, "toggle", "Audio mute toggled."),
    ],
)
def test_mute_sets_explicit_state_and_retains_toggle(monkeypatch, muted, flag, message):
    calls = []
    monkeypatch.setattr(system, "_run", lambda command: calls.append(command) or "ok")
    assert build_registry(system.mute).call("system.mute", {"muted": muted}) == message
    assert calls == [["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", flag]]
