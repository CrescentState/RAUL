"""Fresh browser inventory and one-use, request-authorized close plans."""

from __future__ import annotations

import json
import secrets
import time
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..safety.permissions import Tier
from .registry import ToolClarification, ToolError, tool

if TYPE_CHECKING:
    from ..browser.bridge import BrowserBridge


class Tab(BaseModel):
    model_config = ConfigDict(strict=True)
    id: int = Field(ge=0)
    windowId: int = Field(ge=0)
    title: str
    url: str
    active: bool
    pinned: bool | None


class Window(BaseModel):
    model_config = ConfigDict(strict=True)
    id: int = Field(ge=0)
    focused: bool
    createdAt: int = Field(ge=0)
    tabs: list[Tab]


_bridge: BrowserBridge | None = None
_plans: dict[str, dict] = {}
_warnings: list[str] = []


def configure(bridge: BrowserBridge | None) -> None:
    global _bridge
    _bridge = bridge
    _plans.clear()


def _inventory(allow_partial=False) -> list[dict]:
    global _warnings
    _warnings = []
    if _bridge is None:
        raise ToolError(
            "Browser bridge is not running. Start raul chat after one-time browser setup."
        )
    clients = _bridge.connected()
    if not clients and not hasattr(_bridge, "guest"):
        raise ToolError(
            "No browser profiles connected. Pair the RAUL extension; other browsers may be open."
        )
    windows = []
    for client in clients:
        try:
            result = _bridge.request(client["session"], {"action": "list"})
            if not isinstance(result.get("windows"), list):
                raise ToolError("Invalid browser inventory")
            for raw in result["windows"]:
                window = Window.model_validate(raw)
                if any(tab.windowId != window.id for tab in window.tabs):
                    raise ToolError("Browser inventory contains a moved tab; refresh it.")
                windows.append(
                    {
                        "id": f"{client['session']}:w:{window.id}",
                        "browser": client["browser"],
                        "profile": client["profile"],
                        "profile_id": client.get("profile_id", ""),
                        "session": client["session"],
                        "focused": window.focused,
                        "createdAt": window.createdAt,
                        "tabs": [
                            {**tab.model_dump(), "key": f"{client['session']}:t:{tab.id}"}
                            for tab in window.tabs
                        ],
                    }
                )
        except (ToolError, ValueError, OSError) as exc:
            if not allow_partial:
                raise
            _warnings.append(f"Profile {client['profile']} unavailable: {exc}")
    if hasattr(_bridge, "guest"):
        try:
            guest = _bridge.guest({"action": "list"})
            for raw in guest["windows"]:
                window = Window.model_validate(raw)
                session = raw["session"]
                windows.append(
                    {
                        **raw,
                        "id": f"{session}:w:{window.id}",
                        "tabs": [
                            {**tab.model_dump(), "key": f"{session}:t:{tab.id}"}
                            for tab in window.tabs
                        ],
                    }
                )
        except (ToolError, ValueError, OSError) as exc:
            if not allow_partial:
                raise
            _warnings.append(f"Guest coverage unavailable: {exc}")
    for window in windows:
        window.setdefault("backend", "extension")
        window.setdefault("mode", "regular")
    ids = [tab["key"] for window in windows for tab in window["tabs"]]
    if len(ids) != len(set(ids)):
        raise ToolError("Duplicate browser tab IDs; refresh the inventory.")
    return windows


@tool(
    "browser.list",
    description=(
        "List fresh browser windows/tabs with exact IDs, titles, URLs, active/pinned status. "
        "Includes ordinary profiles and Guest windows. Unavailable/private windows are excluded."
    ),
    writes=False,
)
def list_tabs(browser: str = "", profile: str = "", profile_id: str = "") -> str:
    windows = [
        window
        for window in _inventory(allow_partial=True)
        if (not browser or window["browser"].casefold() == browser.casefold())
        and (not profile or window["profile"].casefold() == profile.casefold())
        and (not profile_id or window.get("profile_id") == profile_id)
    ]
    return json.dumps(
        {
            "coverage": "Connected ordinary/Guest windows only; unpaired/private windows excluded.",
            "windows": windows,
            "warnings": list(_warnings),
            "complete": not _warnings,
        },
        ensure_ascii=False,
    )


def _selection_choices(selected, kind):
    return (
        [
            {
                "label": f"{w['browser']} / {w['profile']} / {w['id']}",
                "args": {"window_id": w["id"], "latest": False, "expected_tabs": w["tabs"]},
            }
            for w in selected
        ]
        if kind == "windows"
        else [
            {
                "label": (
                    f"{w['browser']} / {w['profile']} / {t['key']} / {t['title']} / {t['url']}"
                ),
                "args": {"tab_ids": [t["key"]], "latest": False, "expected_tabs": [t]},
            }
            for w in selected
            for t in w["tabs"]
        ]
    )


@tool(
    "browser.prepare_close",
    description=(
        "Preview tabs to close; returns plan_id for browser.close. Filter by browser/profile, "
        "window_id, tab_ids (keys from browser.list), or query substring in title/URL. "
        "kind='windows' selects matched windows' tabs. latest selects newest observed window. "
        "Set all_matches=true ONLY when user explicitly says all matching tabs/windows. "
        "Ambiguous selections fail without closing anything."
    ),
    writes=False,
)
def prepare_close(
    kind: Literal["tabs", "windows"] = "tabs",
    browser: str = "",
    profile: str = "",
    query: str = "",
    window_id: str = "",
    tab_ids: list[str] | None = None,
    all_matches: bool = False,
    latest: bool = False,
    profile_id: str = "",
    expected_tabs: list[dict] | None = None,
) -> str:
    if not (
        query.strip() or window_id or tab_ids or all_matches or latest or profile or profile_id
    ):
        raise ToolError(
            "Choose a tab/window, a search query, latest window, or explicit all_matches."
        )
    if latest and (kind != "windows" or all_matches or tab_ids or window_id):
        raise ToolError("latest requires kind=windows and cannot combine with all or exact IDs.")
    windows = [
        window
        for window in _inventory(allow_partial=True)
        if (not browser or window["browser"].casefold() == browser.casefold())
        and (not profile or window["profile"].casefold() == profile.casefold())
        and (not profile_id or window.get("profile_id") == profile_id)
        and (not window_id or window["id"] == window_id)
    ]
    if _warnings and not (window_id or tab_ids):
        guest_only = all(w.startswith("Guest coverage") for w in _warnings)
        if not (guest_only and profile and profile.casefold() != "guest"):
            raise ToolError(
                "Inventory coverage incomplete; choose exact known IDs or restore discovery"
            )
    query = query.strip().casefold()
    expected = {tab["key"]: tab for tab in expected_tabs} if expected_tabs else {}
    if expected:
        current = {tab["key"]: tab for window in windows for tab in window["tabs"]}
        fields = ("id", "windowId", "title", "url", "pinned")
        if any(
            key not in current or any(current[key].get(f) != tab.get(f) for f in fields)
            for key, tab in expected.items()
        ):
            raise ToolError("Selected tabs changed or disappeared; refresh the selection.")
    selected = []
    for window in windows:
        matches = [
            tab
            for tab in window["tabs"]
            if (not query or query in tab["title"].casefold() or query in tab["url"].casefold())
            and (not tab_ids or tab["key"] in tab_ids)
            and (not expected or tab["key"] in expected)
        ]
        if matches:
            tabs = (
                [t for t in window["tabs"] if not expected or t["key"] in expected]
                if kind == "windows"
                else matches
            )
            selected.append({**window, "tabs": tabs})
    if not selected:
        raise ToolError("No matching tabs/windows in connected profiles. Nothing closed.")
    if latest:
        if any(window["mode"] == "guest" for window in selected):
            raise ToolClarification(
                "Guest window opening order is unknown. Choose a window.",
                _selection_choices(selected, kind),
            )
        sessions = {window["session"] for window in selected}
        if any(
            not any(w["createdAt"] > 0 for w in selected if w["session"] == session)
            for session in sessions
        ):
            raise ToolClarification(
                "Some window opening order is unknown. Choose a window.",
                _selection_choices(selected, kind),
            )
        known = [window for window in selected if window["createdAt"] > 0]
        if not known:
            raise ToolClarification(
                "Opening order of existing windows is unknown. Choose a window.",
                _selection_choices(selected, kind),
            )
        newest = max(window["createdAt"] for window in known)
        selected = [window for window in known if window["createdAt"] == newest]
    if not selected:
        raise ToolError("No matching tabs/windows in connected profiles. Nothing closed.")
    keys = {tab["key"] for window in selected for tab in window["tabs"]}
    if tab_ids and not set(tab_ids).issubset(keys):
        raise ToolError(
            "Some requested tab IDs are missing or excluded by filters; refresh the list."
        )
    count = len(selected) if kind == "windows" else len(keys)
    if count > 1 and not (all_matches or tab_ids):
        raise ToolClarification(
            "Ambiguous selection; choose a tab/window, or explicitly request all.",
            _selection_choices(selected, kind),
        )
    now = time.monotonic()
    for key in list(_plans):
        if _plans[key]["expires"] < now:
            del _plans[key]
    if len(_plans) >= 100:
        raise ToolError("Too many pending close previews; wait for previews to expire.")
    plan_id = secrets.token_hex(8)
    _plans[plan_id] = {"expires": now + 120, "windows": selected}
    return json.dumps(
        {
            "plan_id": plan_id,
            "expires_in_seconds": 120,
            "tab_count": len(keys),
            "windows": selected,
        },
        ensure_ascii=False,
    )


def close_preview(plan_id: str) -> dict:
    plan = _plans.get(plan_id)
    if plan is None or plan["expires"] < time.monotonic():
        raise ToolError("Close preview is missing or expired; prepare a new one.")
    return {"plan_id": plan_id, "windows": plan["windows"]}


@tool(
    "browser.close",
    tier=Tier.CONFIRM,
    description=(
        "Execute a browser.prepare_close plan_id for an explicitly requested selection. "
        "Plan expires in 120 seconds and can only execute once. Never invent a plan_id."
    ),
)
def close(plan_id: str) -> str:
    close_preview(plan_id)
    plan = _plans.pop(plan_id)
    if _bridge is None:
        raise ToolError("Browser bridge disconnected; nothing sent.")
    groups: dict[str, list[dict]] = {}
    for window in plan["windows"]:
        groups.setdefault(window["session"], []).extend(
            {key: value for key, value in tab.items() if key != "key"} for tab in window["tabs"]
        )
    results = []
    for session, tabs in groups.items():
        try:
            result = _bridge.request(session, {"action": "close", "tabs": tabs})
            closed = result.get("closed")
            failed = result.get("failed")
            if not isinstance(closed, list) or not isinstance(failed, list):
                raise ToolError("Invalid closure receipt; outcome unknown. Refresh inventory.")
            reported = closed + [item.get("id") for item in failed if isinstance(item, dict)]
            if (
                any(type(item) is not int for item in reported)
                or len(reported) != len(tabs)
                or set(reported) != {tab["id"] for tab in tabs}
            ):
                raise ToolError("Incomplete closure receipt; outcome unknown. Refresh inventory.")
            results.append({"session": session, **result})
        except ToolError as exc:
            results.append({"session": session, "error": str(exc)})
    if any(result.get("error") or result.get("failed") for result in results):
        raise ToolError(
            json.dumps(
                {
                    "results": results,
                    "warning": "Some closures failed or are uncertain; refresh before acting.",
                }
            )
        )
    return json.dumps(
        {
            "results": results,
            "coverage": "Ordinary/Guest windows only; unpaired and private windows are excluded.",
        }
    )
