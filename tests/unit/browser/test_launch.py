import json
from pathlib import Path

import pytest

from raul.browser import profiles
from raul.config import RaulConfig
from raul.core.agent import Agent
from raul.core.routing import browser_launch_action
from raul.safety.permissions import PermissionManager
from raul.tools import browser, browser_launch
from raul.tools.registry import ToolError, ToolRegistry


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "brave"
    root.mkdir()
    (root / "Local State").write_text(
        json.dumps(
            {
                "profile": {
                    "last_used": "Default",
                    "info_cache": {
                        "Default": {"name": "Personal"},
                        "Profile 1": {"name": "Professional"},
                    },
                }
            }
        )
    )
    for directory, name in [("Default", "Personal"), ("Profile 1", "Professional")]:
        (root / directory).mkdir()
        (root / directory / "Preferences").write_text(json.dumps({"profile": {"name": name}}))
    profiles.configure(
        {"browser": "com.brave.Browser.desktop", "chrome": "google-chrome.desktop"}, tmp_path
    )
    monkeypatch.setattr(profiles, "roots", lambda: {"brave": root, "chrome": tmp_path / "chrome"})
    monkeypatch.setattr(profiles, "executable", lambda _: "/fake/browser")
    calls = []
    monkeypatch.setattr(
        profiles.subprocess, "Popen", lambda command, **kwargs: calls.append(command)
    )
    return root, calls


def test_discover_closed_profiles_and_alias(setup):
    items, _ = profiles.inventory("Brave")
    assert {p["name"] for p in items} == {"Personal", "Professional"}
    target = next(p for p in items if p["name"] == "Professional")
    profiles.save_alias("Brave", "Work", target["id"])
    assert profiles.resolve("Brave", "work") == target
    assert profiles.resolve("Brave", "professional") == target
    assert profiles._alias_file.stat().st_mode & 0o777 == 0o600


def test_named_launch_targets_exact_directory_and_url(setup):
    _, calls = setup
    plan = profiles.prepare("Brave", "Professional", url="https://example.com/")
    result = json.loads(profiles.launch(plan["plan_id"]))
    assert result["profile"] == "Professional"
    assert "--profile-directory=Profile 1" in calls[0]
    assert calls[0][-1] == "https://example.com/"
    assert "--guest" not in calls[0]
    with pytest.raises(ToolError):
        profiles.launch(plan["plan_id"])


def test_guest_never_creates_persistent_profile(setup):
    root, calls = setup
    before = set(root.iterdir())
    plan = profiles.prepare("Brave", guest=True)
    assert not plan["create_required"]
    profiles.launch(plan["plan_id"])
    assert "--guest" in calls[0]
    assert not any(v.startswith("--profile-directory") for v in calls[0])
    assert set(root.iterdir()) == before
    with pytest.raises(ToolError):
        profiles.prepare("Brave", "Work", True)


def test_creation_is_only_a_proposal_until_execution(setup, monkeypatch):
    root, calls = setup
    plan = profiles.prepare("Brave", "Study", url="https://example.com/")
    assert plan["status"] == "PROFILE_NOT_FOUND" and plan["create_required"]
    assert not calls and not any(p.name.startswith("RAUL-") for p in root.iterdir())
    created = []

    def create(key, name, url):
        created.append((key, name, url))
        return {"id": "new", "name": name, "directory": "new", "browser": key, "available": True}

    monkeypatch.setattr(profiles, "create_profile", create)
    assert json.loads(profiles.launch(plan["plan_id"]))["profile"] == "Study"
    assert created == [("brave", "Study", "https://example.com/")]
    assert not calls  # Creation already requested the target window; do not launch twice.


def test_changed_inventory_and_expired_plan_do_not_launch(setup):
    root, calls = setup
    plan = profiles.prepare("Brave", "Study")
    folder = root / "RAUL-concurrent"
    folder.mkdir()
    (folder / "Preferences").write_text(json.dumps({"profile": {"name": "Study"}}))
    with pytest.raises(ToolError, match="appeared"):
        profiles.launch(plan["plan_id"])
    plan = profiles.prepare("Brave", "Personal")
    profiles._plans[plan["plan_id"]]["expires"] = 0
    with pytest.raises(ToolError, match="expired"):
        profiles.launch(plan["plan_id"])
    assert not calls


def test_corrupt_metadata_does_not_propose_creation(setup):
    root, calls = setup
    (root / "Local State").write_text("broken")
    with pytest.raises(ToolError, match="inventory unavailable"):
        profiles.prepare("Brave", "Study")
    assert not calls


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "file:///etc/passwd", "https://exa mple.com"]
)
def test_url_boundary(setup, url):
    with pytest.raises(ToolError):
        profiles.prepare("Brave", "Personal", url=url)


def test_ambiguous_and_stale_aliases_do_not_guess(setup):
    root, _ = setup
    items, _ = profiles.inventory("brave")
    profiles.save_alias("brave", "Personal", items[1]["id"])
    with pytest.raises(ToolError, match="Ambiguous"):
        profiles.resolve("brave", "Personal")
    profiles.save_alias("brave", "Work", items[1]["id"])
    (root / "Profile 1").rename(root / "removed")
    # Metadata still names the missing profile, so it is unavailable, not new.
    with pytest.raises(ToolError, match="unavailable"):
        profiles.resolve("brave", "Work")


class Model:
    def token_count(self, messages):
        return 0

    def context_capacity(self):
        return 8192

    def decide(self, messages):
        raise AssertionError("Must route explicit profile commands")

    def stream_text(self, messages):
        raise AssertionError("Must report actual launch result")


@pytest.mark.parametrize(
    "text,guest,name",
    [
        ("open Work profile in Brave", False, "Work"),
        ("open guest browser in brave", True, ""),
        ("Open https://example.com in Professional profile in Brave", False, "Professional"),
    ],
)
def test_profile_modifiers_are_preserved(setup, text, guest, name):
    action = browser_launch_action(text)
    assert action.args.get("guest", False) == guest and action.args.get("profile", "") == name


def test_agent_creation_denial_does_not_create(setup):
    _, calls = setup
    registry = ToolRegistry()
    registry.register_all([browser_launch.prepare_open, browser_launch.open_browser])
    prompts = []

    def deny(tool, args):
        prompts.append(profiles.preview(args["plan_id"]))
        return False

    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), Model(), registry, PermissionManager(deny)
    )
    result = agent.respond("open Study profile in Brave")
    assert not prompts and not calls
    assert "was not found" in result.text
    assert agent.respond("cancel").text == "Pending task cancelled."
    assert not calls


def test_partial_browser_listing_survives_guest_error(monkeypatch):
    class Bridge:
        def connected(self):
            return [{"session": "one", "browser": "Brave", "profile": "Professional"}]

        def request(self, *_):
            return {"windows": [{"id": 1, "focused": True, "createdAt": 0, "tabs": []}]}

        def guest(self, *_):
            raise ToolError("Guest discovery unavailable")

    browser.configure(Bridge())
    try:
        result = json.loads(browser.list_tabs())
        assert len(result["windows"]) == 1 and result["warnings"] and not result["complete"]
        with pytest.raises(ToolError):
            browser.prepare_close(all_matches=True)
    finally:
        browser.configure(None)


def test_creation_seeds_only_new_directory(setup, monkeypatch):
    from types import SimpleNamespace

    root, _ = setup
    originals = {str(p): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    monkeypatch.setattr(profiles, "_spawn", lambda *_a, **_k: None)
    monkeypatch.setattr(
        profiles.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout='{"verified":true}')
    )
    target = profiles.create_profile("brave", "Study")
    assert target["name"] == "Study"
    for name, content in originals.items():
        assert Path(name).read_bytes() == content
    assert (root / target["directory"] / "Preferences").stat().st_mode & 0o777 == 0o600


def test_unverified_creation_is_not_retried(setup, monkeypatch):
    from types import SimpleNamespace

    root, _ = setup
    monkeypatch.setattr(profiles, "_spawn", lambda *_a, **_k: None)
    monkeypatch.setattr(
        profiles.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout='{"verified":false}')
    )
    plan = profiles.prepare("brave", "Study")
    with pytest.raises(ToolError, match="outcome unknown"):
        profiles.launch(plan["plan_id"])
    with pytest.raises(ToolError, match="missing"):
        profiles.launch(plan["plan_id"])
    assert len(list(root.glob("RAUL-*"))) == 1


def test_null_accessibility_frame_is_reported_without_attribute_crash(monkeypatch):
    import os
    import sys
    import types

    from raul.browser import guest

    class App:
        def get_name(self):
            return "Brave Browser"

        def get_process_id(self):
            return os.getpid()

        def get_child_count(self):
            return 1

        def get_child_at_index(self, _):
            return None

    class Desktop:
        def get_child_count(self):
            return 1

        def get_child_at_index(self, _):
            return App()

    gi = types.ModuleType("gi")
    gi.require_version = lambda *_: None
    repository = types.ModuleType("gi.repository")
    repository.Atspi = types.SimpleNamespace(get_desktop=lambda _: Desktop())
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    assert list(guest.walk(None)) == []
    with pytest.raises(ValueError, match="inventory is changing"):
        guest.discover()


def test_client_profile_key_separates_same_named_profiles(monkeypatch):
    class Bridge:
        def connected(self):
            return [
                {
                    "session": "one",
                    "browser": "Brave",
                    "profile": "Work",
                    "profile_id": "target-one",
                },
                {
                    "session": "two",
                    "browser": "Brave",
                    "profile": "Work",
                    "profile_id": "target-two",
                },
            ]

        def request(self, session, command):
            return {
                "windows": [
                    {
                        "id": 1,
                        "focused": True,
                        "createdAt": 1,
                        "tabs": [
                            {
                                "id": 1,
                                "windowId": 1,
                                "title": session,
                                "url": "https://example.com",
                                "active": True,
                                "pinned": False,
                            }
                        ],
                    }
                ]
            }

    browser.configure(Bridge())
    try:
        result = json.loads(
            browser.prepare_close(kind="windows", profile_id="target-one", all_matches=True)
        )
        assert len(result["windows"]) == 1 and result["windows"][0]["session"] == "one"
    finally:
        browser.configure(None)


def test_named_launch_executes_without_redundant_confirmation(setup):
    _, calls = setup
    profiles.save_alias("brave", "Work", profiles.resolve("brave", "Professional")["id"])
    registry = ToolRegistry()
    registry.register_all([browser_launch.prepare_open, browser_launch.open_browser])
    approved = []

    def confirm(_name, args):
        approved.append(profiles.preview(args["plan_id"]))
        return True

    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), Model(), registry, PermissionManager(confirm)
    )
    result = agent.respond("open Work profile in Brave")
    assert result.tool_events[-1].ok and not approved
    assert len(calls) == 1 and "--profile-directory=Profile 1" in calls[0]


def test_private_launch_cannot_be_substituted_with_guest(setup):
    from raul.core.actions import Action

    _, calls = setup

    class WrongModel(Model):
        def decide(self, messages):
            return Action(
                action="tool", tool="browser.prepare_open", args={"browser": "Brave", "guest": True}
            )

    registry = ToolRegistry()
    registry.register_all([browser_launch.prepare_open, browser_launch.open_browser])
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")),
        WrongModel(),
        registry,
        PermissionManager(lambda *_: True),
    )
    result = agent.respond("open a private window in Brave")
    assert not calls and "unsupported" in result.text


def test_native_context_returns_directory_without_live_metadata_cache(tmp_path):
    from raul.browser.native import profile_name

    root = tmp_path
    (root / "Local State").write_text("{}")
    folder = root / "RAUL-new"
    (folder / "Local Extension Settings/trusted").mkdir(parents=True)
    (folder / "Preferences").write_text(json.dumps({"profile": {"name": "Study"}}))
    marker = "83ff2ce6-187e-4615-8c42-08aaa5539ccd"
    (folder / "Local Extension Settings/trusted/000001.log").write_text(marker)
    assert profile_name(root, "trusted", marker, details=True) == {
        "name": "Study",
        "directory": "RAUL-new",
    }


def test_alias_command_saves_actual_profile_mapping_after_confirmation(setup):
    registry = ToolRegistry()
    registry.register(browser_launch.profile_alias)
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")),
        Model(),
        registry,
        PermissionManager(lambda *_: True),
    )
    result = agent.respond("Use Work as an alias for Professional in Brave")
    assert result.tool_events[0].ok
    assert profiles.resolve("brave", "Work")["name"] == "Professional"


def test_followup_task_stays_in_newly_launched_profile(setup):
    from raul.core.actions import Action

    _, calls = setup
    registry = ToolRegistry()
    registry.register_all(
        [browser_launch.prepare_open, browser_launch.open_browser, browser.list_tabs]
    )
    observed = []
    registry.get("browser.list").func = lambda **args: observed.append(args) or "listed"

    class TaskModel(Model):
        def __init__(self):
            self.actions = iter(
                [
                    Action(
                        action="tool",
                        tool="browser.prepare_open",
                        args={"browser": "Brave", "profile": "Professional"},
                    ),
                    "open",
                    Action(action="tool", tool="browser.list", args={}),
                    Action(action="answer"),
                ]
            )
            self.agent = None

        def decide(self, messages):
            action = next(self.actions)
            if action == "open":
                return Action(
                    action="tool",
                    tool="browser.open",
                    args={"plan_id": next(iter(profiles._plans))},
                )
            return action

        def stream_text(self, messages):
            yield "Listed the requested profile."

    agent = Agent(
        RaulConfig(persona_file=Path("/missing")),
        TaskModel(),
        registry,
        PermissionManager(lambda *_: True),
    )
    result = agent.respond("Please launch Professional in Brave and show its tabs")
    assert len(calls) == 1 and observed[0]["profile"] == "Professional"
    assert observed[0]["profile_id"] == profiles.resolve("brave", "Professional")["id"]
    assert "Professional" in result.text and result.text.endswith("listed")


def test_profile_inventory_command_does_not_guess_from_history(setup):
    registry = ToolRegistry()
    registry.register(browser_launch.profiles)
    agent = Agent(RaulConfig(persona_file=Path("/missing")), Model(), registry, PermissionManager())
    result = agent.respond("List available profiles in Brave")
    assert "Brave has 2 profiles:" in result.text
    assert "Personal" in result.text and "Professional" in result.text
    assert '"profiles"' not in result.text
    payload = json.loads(result.tool_events[0].result)
    assert {p["name"] for p in payload["profiles"]} == {"Personal", "Professional"}


def test_latest_refuses_unknown_order_from_another_profile():
    class Bridge:
        def connected(self):
            return [
                {"session": "old", "browser": "Brave", "profile": "Personal"},
                {"session": "new", "browser": "Brave", "profile": "Work"},
            ]

        def request(self, session, command):
            return {
                "windows": [
                    {
                        "id": 1,
                        "focused": False,
                        "createdAt": 100 if session == "old" else 0,
                        "tabs": [
                            {
                                "id": 1,
                                "windowId": 1,
                                "title": "tab",
                                "url": "https://example.com",
                                "active": True,
                                "pinned": False,
                            }
                        ],
                    }
                ]
            }

    browser.configure(Bridge())
    try:
        with pytest.raises(ToolError, match="unknown"):
            browser.prepare_close(kind="windows", browser="Brave", latest=True)
    finally:
        browser.configure(None)


def explicit_agent(funcs):
    registry = ToolRegistry()
    registry.register_all(funcs)
    return Agent(
        RaulConfig(persona_file=Path("/missing")),
        Model(),
        registry,
        PermissionManager(lambda *_: pytest.fail("Unexpected approval prompt")),
    )


def add_profile(root, directory, name):
    folder = root / directory
    folder.mkdir()
    (folder / "Preferences").write_text(json.dumps({"profile": {"name": name}}))


def test_prefix_ambiguity_resumes_original_task_by_actual_profile_name(setup):
    root, calls = setup
    # Change the one exact name into two concrete variations.
    state = json.loads((root / "Local State").read_text())
    state["profile"]["info_cache"]["Profile 1"]["name"] = "Professional 1"
    (root / "Local State").write_text(json.dumps(state))
    (root / "Profile 1/Preferences").write_text(json.dumps({"profile": {"name": "Professional 1"}}))
    add_profile(root, "Profile 2", "Professional 2")
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    result = agent.respond("open Professional profile in Brave and open https://example.com")
    assert not calls and "Professional 1" in result.text and "Professional 2" in result.text
    assert all("CREATE" not in choice["label"] for choice in agent.tasks.pending["choices"])
    result = agent.respond("Professional 2")
    assert result.tool_events[-1].ok
    assert len(calls) == 1 and "--profile-directory=Profile 2" in calls[0]
    assert calls[0][-1] == "https://example.com"
    assert agent.tasks.pending is None


def test_exact_name_wins_over_partial_matches_and_numeric_tokens_are_distinct(setup):
    root, _ = setup
    add_profile(root, "Profile 2", "Professional 2")
    add_profile(root, "Profile 3", "Professional 10")
    assert profiles.resolve("brave", "Professional")["directory"] == "Profile 1"
    assert profiles.resolve("brave", "Professional 1") is None
    assert profiles.resolve("brave", "Profession") is None  # Only word-boundary prefixes.
    assert profiles.resolve("brave", "Professional 2")["directory"] == "Profile 2"


def test_missing_profile_creation_yes_resumes_once(setup, monkeypatch):
    _, calls = setup
    created = []

    def create(key, name, url):
        created.append((key, name, url))
        return {"id": "new", "name": name, "directory": "new", "browser": key, "available": True}

    monkeypatch.setattr(profiles, "create_profile", create)
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    assert "was not found" in agent.respond("open Study profile in Brave").text
    assert not created and not calls
    result = agent.respond("yes")
    assert result.tool_events[-1].ok and created == [("brave", "Study", "")]
    assert not calls


def test_missing_profile_can_choose_existing_without_creating(setup):
    _, calls = setup
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    agent.respond("open Work profile in Brave")
    result = agent.respond("Professional")
    assert result.tool_events[-1].ok and len(calls) == 1
    assert "--profile-directory=Profile 1" in calls[0]


def test_explicit_create_needs_no_approval_and_existing_name_conflicts(setup, monkeypatch):
    _, calls = setup
    created = []

    def create(key, name, url):
        created.append(name)
        return {"id": "new", "name": name, "directory": "new", "browser": key, "available": True}

    monkeypatch.setattr(profiles, "create_profile", create)
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    assert agent.respond("create Study profile in Brave").tool_events[-1].ok
    assert created == ["Study"] and not calls
    assert "already exists" in agent.respond("create Personal profile in Brave").text
    assert created == ["Study"] and not calls


def test_ambiguity_preflight_avoids_partial_effects_and_cancel_clears_task(setup):
    _, calls = setup
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    result = agent.respond("open Personal profile in Brave then open Missing profile in Brave")
    assert "was not found" in result.text and not calls
    assert "cancelled" in agent.respond("cancel").text
    assert not calls and agent.tasks.pending is None


def test_changed_profile_and_expired_clarification_do_not_launch(setup):
    root, calls = setup
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    agent.respond("open Work profile in Brave")
    (root / "Profile 1").rename(root / "removed")
    assert "unavailable" in agent.respond("Professional").text
    assert not calls
    agent.respond("open Missing profile in Brave")
    agent.tasks.pending["time"] = 0
    assert "expired" in agent.respond("1").text
    assert not calls


def test_profile_rename_during_choice_requires_new_request(setup):
    root, calls = setup
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    agent.respond("open Work profile in Brave")
    state = json.loads((root / "Local State").read_text())
    state["profile"]["info_cache"]["Profile 1"]["name"] = "Renamed"
    (root / "Local State").write_text(json.dumps(state))
    assert "Profile changed" in agent.respond("Professional").text
    assert not calls


def test_named_profile_filter_uses_actual_name_and_stable_id(setup):
    registry = ToolRegistry()
    registry.register(browser.list_tabs)
    observed = []
    registry.get("browser.list").func = lambda **args: observed.append(args) or "listed"
    profiles.save_alias("brave", "Work", profiles.resolve("brave", "Professional")["id"])
    agent = Agent(RaulConfig(persona_file=Path("/missing")), Model(), registry, PermissionManager())
    assert agent.respond("List tabs in Work profile in Brave").text == "listed"
    assert observed[0]["profile"] == "Professional"
    assert observed[0]["profile_id"] == profiles.resolve("brave", "Professional")["id"]


def test_model_routed_profile_question_gets_natural_reply_with_raw_tool_data(setup):
    from raul.core.actions import Action

    class QuestionModel(Model):
        def decide(self, messages):
            return Action(action="tool", tool="browser.profiles", args={"browser": "brave"})

    registry = ToolRegistry()
    registry.register(browser_launch.profiles)
    agent = Agent(
        RaulConfig(persona_file=Path("/missing")), QuestionModel(), registry, PermissionManager()
    )
    chunks = []
    agent.on_text = chunks.append
    result = agent.respond("which all profiles are there in brave")
    assert result.text == "".join(chunks)
    assert "Brave has 2 profiles" in result.text
    assert "Professional" in result.text and "Personal" in result.text
    assert "not connected to RAUL" in result.text
    assert "directory" not in result.text and '"profiles"' not in result.text
    assert json.loads(result.tool_events[0].result)["profiles"]
    assert agent.history.messages()[-1]["content"] == result.text
    raw = agent.respond("List Brave profiles as JSON")
    assert json.loads(raw.text)["profiles"]


@pytest.mark.parametrize(
    "text,profile,new_tab",
    [
        ("open a tab in mgmits.ac.in profile in chrome", "mgmits.ac.in", True),
        ("open a new tab in Professional profile in brave", "Professional", True),
        ("open another tab in Work in chrome", "Work", True),
        ("open a tab inside my Work profile in chrome", "Work", True),
        ("open a window in Work profile in chrome", "Work", False),
        ('open a tab in "School Work" profile in chrome', "School Work", True),
    ],
)
def test_tab_and_window_grammar_separates_action_from_profile(text, profile, new_tab):
    action = browser_launch_action(text)
    assert action.args["profile"] == profile
    assert action.args["new_tab"] is new_tab


def test_reported_tab_request_typo_cannot_create_profile(setup, monkeypatch):
    root, calls = setup
    state = {
        "profile": {
            "last_used": "Default",
            "info_cache": {
                "Default": {"name": "mgits.ac.in"},
                "Profile 1": {"name": "personal"},
            },
        }
    }
    (root / "Local State").write_text(json.dumps(state))
    monkeypatch.setattr(profiles, "roots", lambda: {"brave": root, "chrome": root})
    monkeypatch.setattr(
        profiles, "create_profile", lambda *_: pytest.fail("Tab request created profile")
    )
    before = set(root.iterdir())
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    question = agent.respond("open a tab in mgmits.ac.in profile in chrome")
    assert "Profile 'mgmits.ac.in' was not found" in question.text
    assert "Create" not in question.text and "mgits.ac.in" in question.text
    assert not calls and set(root.iterdir()) == before
    assert "Choose an existing profile" in agent.respond("yes").text
    assert not calls and set(root.iterdir()) == before
    result = agent.respond("1")
    assert result.tool_events[-1].ok
    assert len(calls) == 1 and "--profile-directory=Default" in calls[0]
    assert "--new-window" not in calls[0] and calls[0][-1] == "about:blank"
    assert "tab in 'mgits.ac.in'" in result.text
    assert set(root.iterdir()) == before


def test_named_tab_uses_existing_profile_and_optional_url(setup):
    _, calls = setup
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    result = agent.respond(
        "open a tab in Professional profile in Brave and open https://example.com"
    )
    assert result.tool_events[-1].ok
    assert calls[0][-1] == "https://example.com" and "--new-window" not in calls[0]
    assert "--profile-directory=Profile 1" in calls[0]
    assert "tab in 'Professional'" in result.text
    assert json.loads(result.tool_events[-1].result)["new_tab"] is True


def test_missing_tab_profile_cannot_be_created_even_via_plan_execution(setup, monkeypatch):
    _, calls = setup
    monkeypatch.setattr(profiles, "create_profile", lambda *_: pytest.fail("Unexpected creation"))
    plan = profiles.prepare("brave", "Missing", new_tab=True)
    with pytest.raises(ToolError, match="cannot create"):
        profiles.launch(plan["plan_id"])
    assert not calls


def test_create_tab_does_not_mean_create_profile(setup):
    _, calls = setup
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    result = agent.respond("create a tab in Professional profile in Brave")
    assert result.tool_events[-1].ok and len(calls) == 1
    assert "--new-window" not in calls[0]


def test_blank_reply_cannot_authorize_profile_creation(setup):
    _, calls = setup
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    agent.respond("open Missing profile in Brave")
    pending = agent.tasks.pending
    result = agent.respond("   ")
    assert not calls and not any(e.name == "browser.open" for e in result.tool_events)
    assert agent.tasks.pending is pending


def test_create_profile_then_tab_resolves_dependency_after_creation(setup, monkeypatch):
    root, calls = setup
    created = []

    def create(key, name, url):
        created.append(name)
        add_profile(root, "RAUL-study", name)
        return profiles.resolve(key, name)

    monkeypatch.setattr(profiles, "create_profile", create)
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    result = agent.respond(
        "create Study profile in Brave then open a tab in Study profile in Brave"
    )
    assert agent.tasks.pending is None
    assert created == ["Study"]
    assert len(calls) == 1 and "--profile-directory=RAUL-study" in calls[0]
    assert "--new-window" not in calls[0]
    assert result.tool_events[-1].ok


def test_browser_sentence_punctuation_preserves_profile_domain():
    action = browser_launch_action("Open a tab in mgits.ac.in profile in Chrome.")
    assert action.args["profile"] == "mgits.ac.in"
    assert action.args["new_tab"] is True


def test_structured_choice_is_single_use_and_blank_safe(setup):
    _, calls = setup
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    result = agent.respond("open Work profile in Brave")
    choice = result.clarification
    assert result.status == "waiting" and choice is not None
    unchanged = agent.respond("")
    assert unchanged.clarification.id == choice.id
    existing = next(c for c in choice.choices if "Professional" in c.label)
    result = agent.respond_choice(choice.id, existing.id)
    assert result.status == "completed" and len(calls) == 1
    again = agent.respond_choice(choice.id, existing.id)
    assert again.status == "failed" and len(calls) == 1


@pytest.mark.parametrize("url", ["https://example.com/brave.", "https://example.com/chrome?"])
def test_browser_punctuation_does_not_change_url_suffix(url):
    action = browser_launch_action("Open Work profile in Chrome and visit " + url)
    assert action.args["url"] == url


def test_invalid_dependent_url_is_rejected_before_profile_creation(setup, monkeypatch):
    _, calls = setup
    created = []
    monkeypatch.setattr(profiles, "create_profile", lambda *_: created.append(True))
    agent = explicit_agent([browser_launch.prepare_open, browser_launch.open_browser])
    result = agent.respond(
        "Create Study profile in Brave then open a tab in Study profile in Brave and open https:///"
    )
    assert not created and not calls
    assert result.status == "failed"
