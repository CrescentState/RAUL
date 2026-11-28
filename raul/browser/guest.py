"""AT-SPI Guest-only helper; run with system Python (no project imports)."""

import hashlib
import json
import re
import sys
import time
from pathlib import Path

GUEST_BUTTONS = {"Guest", "To delete Guest mode history, close all Guest windows."}


def guest_mode(buttons):
    names = set(buttons)
    if any("incognito" in name.lower() or "private" in name.lower() for name in names):
        return False
    return bool(names & GUEST_BUTTONS)


def walk(node, depth=0):
    if node is None:
        return
    node.get_attributes()
    role = node.get_role_name()
    if depth > 18 or role.startswith("document") or role == "embedded":
        return
    yield node
    for i in range(min(node.get_child_count(), 500)):
        child = node.get_child_at_index(i)
        if child:
            yield from walk(child, depth + 1)


def identity(node):
    return int.from_bytes(hashlib.sha256(node.path.encode()).digest()[:6], "big")


def discover(session=None):
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    desktop = Atspi.get_desktop(0)
    if desktop is None:
        raise ValueError("Desktop accessibility unavailable")
    windows, objects = [], {}
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app is None:
            continue
        brand = {"Brave Browser": "Brave", "Google Chrome": "Chrome"}.get(app.get_name())
        if not brand:
            continue
        pid = app.get_process_id()
        start = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        actual_session = f"guest-{pid}-{start}"
        if session and session != actual_session:
            continue
        session_key = actual_session
        for j in range(app.get_child_count()):
            frame = app.get_child_at_index(j)
            if frame is None:
                raise ValueError("Accessibility object does not exist; inventory is changing")
            if frame.get_role_name() != "frame":
                continue
            nodes = list(walk(frame))
            for _ in range(3):
                if len(nodes) > 1:
                    break
                time.sleep(0.1)
                nodes = list(walk(frame))
            if len(nodes) <= 1:
                raise ValueError("Browser accessibility unavailable; Guest coverage is incomplete")
            buttons = [n.get_name() for n in nodes if n.get_role_name() == "button"]
            if not guest_mode(buttons):
                continue
            tabs = [n for n in nodes if n.get_role_name() == "page tab"]
            address = next(
                (
                    n
                    for n in nodes
                    if n.get_role_name() == "entry" and n.get_name() == "Address and search bar"
                ),
                None,
            )
            if not tabs or address is None:
                raise ValueError("Guest tab strip/address control is inaccessible")
            original = next(
                (n for n in tabs if n.get_state_set().contains(Atspi.StateType.SELECTED)), None
            )
            window_id = identity(frame)
            entries = []
            try:
                for tab in tabs:
                    if tab.get_n_actions() < 1 or not tab.do_action(0):
                        raise ValueError("Cannot select Guest tab for inspection")
                    time.sleep(0.08)
                    url = Atspi.Text.get_text(address, 0, -1)
                    for _ in range(10):
                        if url:
                            break
                        time.sleep(0.05)
                        url = Atspi.Text.get_text(address, 0, -1)
                    tab_id = identity(tab)
                    close = [
                        n
                        for n in walk(tab)
                        if n.get_role_name() == "button" and n.get_name() == "Close"
                    ]
                    if len(close) != 1 or not url:
                        raise ValueError(
                            f"Guest tab not ready: controls={len(close)}, address={bool(url)}"
                        )
                    entries.append(
                        {
                            "id": tab_id,
                            "windowId": window_id,
                            "title": re.sub(
                                r" - (?:Memory usage|High memory usage|Inactive tab) - .*$",
                                "",
                                tab.get_name(),
                            ),
                            "url": url,
                            "active": tab == original,
                            "pinned": None,
                        }
                    )
                    objects[(session_key, tab_id)] = close[0]
            finally:
                if original:
                    original.do_action(0)
            windows.append(
                {
                    "session": session_key,
                    "browser": brand,
                    "profile": "Guest",
                    "backend": "accessibility",
                    "mode": "guest",
                    "id": window_id,
                    "focused": frame.get_state_set().contains(Atspi.StateType.ACTIVE),
                    "createdAt": 0,
                    "tabs": entries,
                }
            )
    return windows, objects


def _run(command):
    windows, objects = discover(command.get("session"))
    if command["action"] == "list":
        return {"windows": windows}
    if command["action"] != "close" or not command.get("tabs"):
        raise ValueError("Invalid Guest command")
    current = {
        tab["id"]: tab
        for window in windows
        if window["session"] == command["session"]
        for tab in window["tabs"]
    }
    for expected in command["tabs"]:
        actual = current.get(expected["id"])
        if not actual or any(actual[key] != expected[key] for key in ("windowId", "url", "title")):
            raise ValueError("Guest selection changed; nothing closed")
    closed, failed = [], []
    for expected in command["tabs"]:
        try:
            fresh, objects = discover(command["session"])
            actual = next(
                (
                    tab
                    for window in fresh
                    if window["session"] == command["session"]
                    for tab in window["tabs"]
                    if tab["id"] == expected["id"]
                ),
                None,
            )
            if not actual or any(actual[k] != expected[k] for k in ("windowId", "title", "url")):
                raise ValueError("Guest tab changed; not closed")
            button = objects[(command["session"], expected["id"])]
            if button.get_n_actions() < 1 or not button.do_action(0):
                raise ValueError("Close action refused")
            closed.append(expected["id"])
        except Exception as exc:
            failed.append({"id": expected["id"], "error": str(exc)})
    return {"closed": closed, "failed": failed}


def _read_inventory(command):
    if command["action"] != "list":
        raise ValueError("Only inventory reads may be retried")
    for attempt in range(3):
        try:
            return _run(command)
        except Exception as exc:
            if "does not exist" not in str(exc) or attempt == 2:
                raise
            time.sleep(0.1)


def run(command):
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    desktop = Atspi.get_desktop(0)
    if desktop is None:
        raise ValueError("Desktop accessibility unavailable")
    focused = None
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app is None:
            continue
        for j in range(app.get_child_count()):
            try:
                frame = app.get_child_at_index(j)
                if frame and frame.get_state_set().contains(Atspi.StateType.ACTIVE):
                    focused = frame
            except Exception:
                continue  # Focus restoration is best-effort when a window has just disappeared.
    try:
        return _read_inventory(command) if command["action"] == "list" else _run(command)
    finally:
        if focused:
            try:
                focused.get_component_iface().grab_focus()
            except Exception:
                pass  # A closed or non-focusable window cannot be restored.


if __name__ == "__main__":
    try:
        print(json.dumps(run(json.load(sys.stdin))))
    except Exception as exc:
        print(json.dumps({"error": str(exc)}))
