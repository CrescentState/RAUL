from __future__ import annotations

import json
import threading
from pathlib import Path

import httpx
import pytest

from raul.browser.bridge import BrowserBridge, Connection, pairing_token
from raul.config import RaulConfig
from raul.core.agent import Agent
from raul.safety.permissions import PermissionManager
from raul.tools import browser, system
from raul.tools.registry import ToolError, ToolRegistry


def tab(tab_id, window_id, title="YouTube", url="https://youtube.com", pinned=False):
    return {
        "id": tab_id,
        "windowId": window_id,
        "title": title,
        "url": url,
        "active": True,
        "pinned": pinned,
    }


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.error = False
        self.profiles = [
            {"session": "brave", "browser": "Brave", "profile": "Personal"},
            {"session": "chrome", "browser": "Chrome", "profile": "Work"},
        ]
        self.windows = {
            "brave": [
                {
                    "id": 1,
                    "focused": False,
                    "createdAt": 10,
                    "tabs": [tab(1, 1), tab(2, 1, "Gmail", "https://mail.google.com")],
                },
                {
                    "id": 2,
                    "focused": True,
                    "createdAt": 20,
                    "tabs": [tab(3, 2, "GitHub", "https://github.com", pinned=True)],
                },
            ],
            "chrome": [{"id": 1, "focused": False, "createdAt": 0, "tabs": [tab(1, 1)]}],
        }

    def connected(self):
        return self.profiles

    def request(self, session, command):
        self.calls.append((session, command))
        if command["action"] == "list":
            return {"windows": self.windows[session]}
        if self.error:
            raise ToolError("disconnected; outcome unknown")
        return {"closed": [t["id"] for t in command["tabs"]], "failed": []}


@pytest.fixture
def bridge():
    value = FakeBridge()
    browser.configure(value)
    yield value
    browser.configure(None)


def plan(**kwargs):
    return json.loads(browser.prepare_close(**kwargs))


def test_inventory_includes_profiles_windows_and_tab_details(bridge):
    inventory = json.loads(browser.list_tabs())
    assert len(inventory["windows"]) == 3
    assert inventory["windows"][0]["tabs"][0]["key"] == "brave:t:1"
    assert inventory["windows"][2]["tabs"][0]["key"] == "chrome:t:1"
    assert inventory["windows"][1]["tabs"][0]["pinned"] is True
    assert "unpaired" in inventory["coverage"]


def test_query_ambiguity_does_not_close_anything(bridge):
    with pytest.raises(ToolError, match="Ambiguous"):
        plan(query="youtube")
    assert all(command["action"] == "list" for _, command in bridge.calls)


def test_query_and_browser_filter_select_exact_tab(bridge):
    result = plan(query="YOUTUBE.COM", browser="brave")
    assert result["tab_count"] == 1
    assert result["windows"][0]["tabs"][0]["key"] == "brave:t:1"


def test_window_query_selects_all_tabs_in_matching_window(bridge):
    result = plan(kind="windows", query="gmail")
    assert result["tab_count"] == 2
    assert result["windows"][0]["id"] == "brave:w:1"


def test_latest_window_is_not_all_windows(bridge):
    result = plan(kind="windows", browser="brave", latest=True)
    assert [window["id"] for window in result["windows"]] == ["brave:w:2"]
    with pytest.raises(ToolError, match="unknown"):
        plan(kind="windows", browser="chrome", latest=True)


def test_all_spans_connected_profiles(bridge):
    result = plan(kind="windows", all_matches=True)
    assert result["tab_count"] == 4
    receipt = json.loads(browser.close(result["plan_id"]))
    assert len(receipt["results"]) == 2
    assert "unpaired" in receipt["coverage"]
    assert bridge.calls[-1] == ("chrome", {"action": "close", "tabs": [tab(1, 1)]})
    with pytest.raises(ToolError, match="missing"):
        browser.close(result["plan_id"])


def test_tab_id_subset_and_missing_id(bridge):
    result = plan(tab_ids=["brave:t:2", "chrome:t:1"])
    assert result["tab_count"] == 2
    with pytest.raises(ToolError, match="missing"):
        plan(tab_ids=["brave:t:2", "absent"])
    with pytest.raises(ToolError, match="Choose"):
        plan()


def test_expiry_and_disconnect_do_not_retry(bridge, monkeypatch):
    result = plan(query="gmail")
    browser._plans[result["plan_id"]]["expires"] = 0
    with pytest.raises(ToolError, match="expired"):
        browser.close(result["plan_id"])
    result = plan(query="gmail")
    bridge.error = True
    with pytest.raises(ToolError, match="unknown"):
        browser.close(result["plan_id"])
    with pytest.raises(ToolError, match="missing"):
        browser.close(result["plan_id"])


def test_disconnected_is_not_no_windows(bridge):
    bridge.profiles = []
    with pytest.raises(ToolError, match="other browsers may be open"):
        browser.list_tabs()


def test_preview_freezes_new_tabs(bridge):
    result = plan(kind="windows", window_id="brave:w:1")
    bridge.windows["brave"][0]["tabs"].append(tab(9, 1))
    browser.close(result["plan_id"])
    sent = bridge.calls[-1][1]["tabs"]
    assert [t["id"] for t in sent] == [1, 2]


def test_pairing_token_is_private_and_persistent(tmp_path):
    path = tmp_path / "token"
    first = pairing_token(path)
    assert len(first) >= 32
    assert pairing_token(path) == first
    assert path.stat().st_mode & 0o777 == 0o600


def test_bridge_command_handoff_and_wrong_session():
    bridge = BrowserBridge("secret")
    result = []
    thread = threading.Thread(target=lambda: result.append(bridge.request("s", {"action": "list"})))
    thread.start()
    command = bridge.poll(Connection(browser="Brave", profile="Personal", session="s"))
    with pytest.raises(ValueError):
        bridge.result(command["id"], "other", {})
    bridge.result(command["id"], "s", {"windows": []})
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert result == [{"windows": []}]
    assert bridge.connected()[0]["session"] == "s"


def test_loopback_auth_and_validation():
    bridge = BrowserBridge("secret", port=0)
    bridge.start()
    try:
        url = f"http://127.0.0.1:{bridge.server.server_address[1]}"
        with httpx.Client(base_url=url, trust_env=False) as client:
            assert client.post("/poll", json={}).status_code == 401
            assert (
                client.post(
                    "/poll", json={}, headers={"Authorization": "Bearer secret"}
                ).status_code
                == 400
            )
            assert (
                client.post(
                    "/result",
                    json={"id": "old", "session": "s", "result": {}},
                    headers={"Authorization": "Bearer secret"},
                ).status_code
                == 400
            )
        replies = []

        def extension():
            with httpx.Client(base_url=url, trust_env=False, timeout=5) as client:
                headers = {"Authorization": "Bearer secret"}
                command = client.post(
                    "/poll",
                    json={
                        "browser": "Brave",
                        "profile": "Personal",
                        "session": "live-test",
                    },
                    headers=headers,
                ).json()
                replies.append(
                    client.post(
                        "/result",
                        json={
                            "id": command["id"],
                            "session": "live-test",
                            "result": {"windows": []},
                        },
                        headers=headers,
                    ).status_code
                )

        thread = threading.Thread(target=extension)
        thread.start()
        assert bridge.request("live-test", {"action": "list"}) == {"windows": []}
        thread.join(timeout=5)
        assert replies == [200]
    finally:
        bridge.close()


class AnswerOnly:
    def decide(self, messages):
        raise AssertionError("Direct browser commands must execute before asking the model")

    def stream_text(self, messages):
        raise AssertionError("Do not invent an explanation for browser execution results")

    def token_count(self, messages):
        return 0

    def context_capacity(self):
        return 8192


def test_plain_open_executes_without_model_decision(monkeypatch):
    registry = ToolRegistry()
    registered = registry.register(system.open_app)
    registered.func = lambda name: f"Requested new {name} window"
    registered.validator = None  # This test substitutes a simulated app launcher.
    agent = Agent(
        RaulConfig(persona_file=Path("/nonexistent")),
        AnswerOnly(),
        registry,
        PermissionManager(lambda *_: True),
    )
    result = agent.respond("open brave")
    assert result.text == "Requested new brave window"
    assert len(result.tool_events) == 1


def test_singular_close_uses_latest_without_confirmation(bridge):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    approved = []

    def confirm(name, args):
        approved.append(browser.close_preview(args["plan_id"]))
        return True

    agent = Agent(
        RaulConfig(persona_file=Path("/nonexistent")),
        AnswerOnly(),
        registry,
        PermissionManager(confirm),
    )
    result = agent.respond("close brave")
    assert [e.name for e in result.tool_events] == ["browser.prepare_close", "browser.close"]
    assert not approved
    assert "brave:w:2" in result.tool_events[0].result
    assert bridge.calls[-1][1]["tabs"][0]["id"] == 3


def test_explicit_close_all_runs_without_redundant_confirmation(bridge):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    agent = Agent(
        RaulConfig(persona_file=Path("/nonexistent")),
        AnswerOnly(),
        registry,
        PermissionManager(lambda *_: False),
    )
    result = agent.respond("close all browsers")
    assert result.tool_events[-1].approved
    assert any(command["action"] == "close" for _, command in bridge.calls)


def test_partial_receipt_is_reported_without_retry(bridge):
    original = bridge.request

    def partial(session, command):
        if command["action"] == "close":
            return {"closed": [1], "failed": [{"id": 2, "error": "changed"}]}
        return original(session, command)

    bridge.request = partial
    result = plan(kind="windows", window_id="brave:w:1")
    with pytest.raises(ToolError, match="changed"):
        browser.close(result["plan_id"])
    with pytest.raises(ToolError, match="missing"):
        browser.close(result["plan_id"])


def test_invalid_receipt_is_uncertain(bridge):
    result = plan(query="gmail")
    bridge.request = lambda *_: {"closed": [], "failed": []}
    with pytest.raises(ToolError, match="unknown"):
        browser.close(result["plan_id"])


def test_stale_and_unexpected_reply_are_rejected():
    bridge = BrowserBridge("secret")
    with pytest.raises(ValueError, match="expired"):
        bridge.result("unknown", "s", {})
    bridge.clients["s"] = {"session": "s", "seen": 0}
    assert bridge.connected() == []


def test_cli_confirmation_shows_exact_targets_without_markup(bridge, monkeypatch):
    from io import StringIO

    from rich.console import Console

    from raul import cli

    result = plan(query="gmail")
    output = StringIO()
    console = Console(file=output, force_terminal=False, width=150)
    monkeypatch.setattr(console, "input", lambda *_: "n")
    monkeypatch.setattr(cli, "console", console)
    assert cli._confirm("browser.close", {"plan_id": result["plan_id"]}) is False
    assert "Gmail" in output.getvalue()
    assert "https://mail.google.com" in output.getvalue()
    assert "Personal" in output.getvalue()


@pytest.mark.parametrize(
    "user_text,ids",
    [
        ("close the YouTube tab in Brave", [1]),
        ("close the window containing Gmail", [1, 2]),
        ("close all Brave windows", [1, 2, 3]),
        ("close all tabs in Brave", [1, 2, 3]),
        ("close all windows in Chrome", [1]),
        ("close the latest window in Brave", [3]),
    ],
)
def test_named_close_commands_execute_exact_selection(bridge, user_text, ids):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    agent = Agent(
        RaulConfig(persona_file=Path("/nonexistent")),
        AnswerOnly(),
        registry,
        PermissionManager(lambda *_: True),
    )
    result = agent.respond(user_text)
    assert result.tool_events[-1].ok
    assert [tab["id"] for tab in bridge.calls[-1][1]["tabs"]] == ids
    assert result.text.startswith(f"Closed {len(ids)} tab(s)")


def test_reconnecting_poll_cannot_deliver_commands_to_abandoned_poll():
    bridge = BrowserBridge("test")
    connection = Connection(browser="Brave", profile="Professional", session="same")
    abandoned = []
    old = threading.Thread(target=lambda: abandoned.append(bridge.poll(connection)))
    old.start()
    with bridge.condition:
        assert bridge.condition.wait_for(lambda: "same" in bridge.clients, timeout=2)
        old_id = bridge.clients["same"]["poll_id"]
    delivered = []
    active = threading.Thread(target=lambda: delivered.append(bridge.poll(connection)))
    active.start()
    with bridge.condition:
        assert bridge.condition.wait_for(
            lambda: bridge.clients["same"]["poll_id"] != old_id, timeout=2
        )
        bridge.pending["command"] = {
            "session": "same",
            "command": {"action": "list"},
            "sent": False,
            "result": None,
        }
        bridge.condition.notify_all()
    old.join(timeout=2)
    active.join(timeout=2)
    assert abandoned == [{}]
    assert delivered == [{"id": "command", "action": "list"}]


def test_ambiguous_tabs_offer_selection_and_resume_without_confirmation(bridge):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")),
        AnswerOnly(),
        registry,
        PermissionManager(lambda *_: pytest.fail("Unexpected approval prompt")),
    )
    result = agent.respond("close YouTube tabs")
    assert "Ambiguous selection" in result.text
    assert all(c["action"] == "list" for _, c in bridge.calls)
    result = agent.respond("2")
    assert result.tool_events[-1].ok
    closes = [(s, c) for s, c in bridge.calls if c["action"] == "close"]
    assert len(closes) == 1 and closes[0][0] == "chrome"
    assert closes[0][1]["tabs"][0]["id"] == 1


def test_changed_tab_does_not_lose_original_query_on_selection(bridge):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), AnswerOnly(), registry, PermissionManager()
    )
    agent.respond("close YouTube tabs")
    bridge.windows["chrome"][0]["tabs"][0].update(title="Editor", url="https://example.com")
    result = agent.respond("2")
    assert "changed or disappeared" in result.text
    assert all(c["action"] == "list" for _, c in bridge.calls)


def test_unknown_window_order_offers_exact_choices(bridge):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), AnswerOnly(), registry, PermissionManager()
    )
    question = agent.respond("close browser")
    assert "unknown" in question.text and agent.tasks.pending
    assert all(c["action"] == "list" for _, c in bridge.calls)
    result = agent.respond("3")
    assert result.tool_events[-1].ok
    assert [(s, c["tabs"][0]["id"]) for s, c in bridge.calls if c["action"] == "close"] == [
        ("chrome", 1)
    ]


def test_exact_tab_command_closes_only_that_tab(bridge):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), AnswerOnly(), registry, PermissionManager()
    )
    assert agent.respond("close tab brave:t:2").tool_events[-1].ok
    assert [
        (s, [t["id"] for t in c["tabs"]]) for s, c in bridge.calls if c["action"] == "close"
    ] == [("brave", [2])]


def test_new_tab_after_window_selection_survives(bridge):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), AnswerOnly(), registry, PermissionManager()
    )
    assert "unknown" in agent.respond("close browser").text
    bridge.windows["brave"][0]["tabs"].append(tab(99, 1, "New work", "https://example.com"))
    assert agent.respond("1").tool_events[-1].ok
    closed = [t["id"] for _, c in bridge.calls if c["action"] == "close" for t in c["tabs"]]
    assert closed == [1, 2]


def test_multiple_explicit_tab_keys_preserve_exact_selection(bridge):
    registry = ToolRegistry()
    registry.register_all([browser.prepare_close, browser.close])
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), AnswerOnly(), registry, PermissionManager()
    )
    assert agent.respond("close these tabs: brave:t:2, chrome:t:1").tool_events[-1].ok
    closed = [(s, [t["id"] for t in c["tabs"]]) for s, c in bridge.calls if c["action"] == "close"]
    assert closed == [("brave", [2]), ("chrome", [1])]
