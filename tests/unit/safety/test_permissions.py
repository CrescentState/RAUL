from __future__ import annotations

from typing import Any

from raul.safety.permissions import PermissionManager, Tier


def test_safe_always_allowed() -> None:
    manager = PermissionManager(confirm=lambda _t, _a: False)
    assert manager.authorize("clock.now", Tier.SAFE, {}) is True


def test_confirm_uses_callback() -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def confirm(tool: str, args: dict[str, Any]) -> bool:
        calls.append((tool, args))
        return True

    manager = PermissionManager(confirm)
    assert manager.authorize("system.open_app", Tier.CONFIRM, {"name": "browser"}) is True
    assert calls == [("system.open_app", {"name": "browser"})]


def test_confirm_refused() -> None:
    manager = PermissionManager(confirm=lambda _t, _a: False)
    assert manager.authorize("system.open_app", Tier.CONFIRM, {}) is False


def test_default_denies_confirm() -> None:
    manager = PermissionManager()
    assert manager.authorize("system.open_app", Tier.CONFIRM, {}) is False


def test_blocked_never_allowed() -> None:
    manager = PermissionManager(confirm=lambda _t, _a: True)
    assert manager.authorize("shell", Tier.BLOCKED, {}) is False


def test_task_authorization_binds_tool_arguments_and_preserves_blocked():
    manager = PermissionManager()
    requested = ("browser.open", {"plan_id": "one"})
    assert manager.authorize("browser.open", Tier.CONFIRM, {"plan_id": "one"}, requested=requested)
    assert not manager.authorize(
        "browser.open", Tier.CONFIRM, {"plan_id": "two"}, requested=requested
    )
    assert not manager.authorize(
        "browser.close", Tier.CONFIRM, {"plan_id": "one"}, requested=requested
    )
    assert not manager.authorize(
        "browser.open", Tier.BLOCKED, {"plan_id": "one"}, requested=requested
    )
