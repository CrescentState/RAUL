"""Read browser-owned profile metadata and prepare exact, single-use launches."""

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

from ..tools.registry import ToolClarification, ToolError

_alias_file: Path | None = None
_apps = {}
_plans = {}
_DESKTOPS = {
    "brave": {"com.brave.Browser.desktop", "brave-browser.desktop"},
    "chrome": {"google-chrome.desktop", "google-chrome-stable.desktop"},
}


class AmbiguousProfile(ToolClarification):
    def __init__(self, choices):
        super().__init__("Ambiguous profile; select an actual profile", choices)


def configure(apps, data_dir):
    global _apps, _alias_file
    _apps = dict(apps)
    _alias_file = Path(data_dir) / "browser-profile-aliases.json"
    _plans.clear()


def roots():
    base = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    return {"brave": base / "BraveSoftware/Brave-Browser", "chrome": base / "google-chrome"}


def brand(browser):
    key = browser.strip().casefold()
    if key == "browser":
        desktop = Path(_apps.get("browser", "")).name
        key = next((name for name, ids in _DESKTOPS.items() if desktop in ids), "browser")
    key = {"google-chrome": "chrome"}.get(key, key)
    if key not in _DESKTOPS:
        raise ToolError("Choose Brave or Chrome")
    if not any(Path(value).name in _DESKTOPS[key] for value in _apps.values()):
        raise ToolError(f"{key} is not in the application allowlist")
    return key


def profile_key(key, root, directory):
    return (
        f"{key}:{hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:16]}:{directory}"
    )


def inventory(browser):
    key = brand(browser)
    root = roots()[key].resolve()
    try:
        state = json.loads((root / "Local State").read_text())
        if not isinstance(state, dict) or not isinstance(state.get("profile", {}), dict):
            raise ValueError("Invalid profile metadata")
        cache = state.get("profile", {}).get("info_cache", {})
        if not isinstance(cache, dict):
            raise ValueError("invalid profile metadata")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ToolError(
            f"{key} profile inventory unavailable; initialize the browser or repair metadata"
        ) from exc
    cache = dict(cache)
    for folder in root.iterdir():
        if folder.name == "Default" or folder.name.startswith(("Profile ", "RAUL-")):
            preferences = folder / "Preferences"
            if folder.name not in cache and preferences.is_file():
                try:
                    name = json.loads(preferences.read_text()).get("profile", {}).get("name")
                except (OSError, ValueError) as exc:
                    raise ToolError("Profile preferences unreadable; inventory incomplete") from exc
                if name:
                    cache[folder.name] = {"name": name}
    result = []
    for directory, info in cache.items():
        if directory in {"Guest Profile", "System Profile"}:
            continue
        if directory in {".", ".."} or Path(directory).name != directory:
            raise ToolError("Unsafe browser profile directory in metadata")
        path = (root / directory).resolve()
        if root not in path.parents:
            raise ToolError("Browser profile escapes its data directory")
        name = info.get("name") if isinstance(info, dict) else None
        if not isinstance(name, str) or not name.strip():
            continue
        result.append(
            {
                "id": profile_key(key, root, directory),
                "browser": key,
                "name": name,
                "directory": directory,
                "available": path.is_dir(),
            }
        )
    return result, state.get("profile", {}).get("last_used", "Default")


def aliases():
    if _alias_file is None:
        raise ToolError("Profile launching is not configured")
    if not _alias_file.exists():
        return {}
    try:
        result = json.loads(_alias_file.read_text())
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (OSError, ValueError) as exc:
        raise ToolError("Profile aliases are unreadable") from exc


def save_alias(browser, alias, profile_id):
    key = brand(browser)
    items, _ = inventory(key)
    target = resolve(key, profile_id)
    if target is not None:
        profile_id = target["id"]
    if not alias.strip() or profile_id not in {p["id"] for p in items if p["available"]}:
        raise ToolError("Choose a valid profile ID and nonempty alias")
    values = aliases()
    values[f"{key}:{alias.strip().casefold()}"] = profile_id
    _alias_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = _alias_file.with_suffix(".tmp-" + secrets.token_hex(4))
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(values, stream)
        temporary.replace(_alias_file)
    finally:
        temporary.unlink(missing_ok=True)
    return f"Saved {key.title()} alias {alias!r} for profile {target['name']!r}."


def resolve(browser, requested):
    key = brand(browser)
    items, last = inventory(key)
    requested = requested.strip()
    if not requested:
        matches = [p for p in items if p["directory"] == last]
    else:
        alias = aliases().get(f"{key}:{requested.casefold()}")
        if alias and alias not in {p["id"] for p in items}:
            raise ToolError("Saved alias is stale; select a profile and update the alias")
        matches = [
            p
            for p in items
            if p["name"].strip().casefold() == requested.casefold()
            or (requested.casefold() == "default" and p["directory"] == "Default")
            or p["id"] == requested
            or p["id"] == alias
        ]
        if not matches:
            matches = [
                p
                for p in items
                if re.match(re.escape(requested.casefold()) + r"(?:\b|$)", p["name"].casefold())
            ]
    if len(matches) > 1:
        raise AmbiguousProfile(matches)
    if matches and not matches[0]["available"]:
        raise ToolError("Profile directory is unavailable")
    if not matches and not requested:
        raise ToolError("Default/last-used profile is unavailable")
    return matches[0] if matches else None


def validate_launch_arguments(browser, profile="", guest=False, url="", new_tab=False):
    key = brand(browser)
    if guest and profile:
        raise ToolError("Guest mode cannot be combined with a named profile")
    if any(c.isspace() for c in url):
        raise ToolError("URL contains whitespace")
    if url and (urlsplit(url).scheme not in {"http", "https"} or not urlsplit(url).hostname):
        if url != "about:blank":
            raise ToolError("Use an http/https URL or about:blank")
    return key


def prepare(browser, profile="", guest=False, url="", *, new_tab=False):
    key = validate_launch_arguments(browser, profile, guest, url, new_tab)
    target = None if guest else resolve(key, profile)
    if (
        not guest
        and target is None
        and (not profile.strip() or len(profile) > 80 or any(ord(c) < 32 for c in profile))
    ):
        raise ToolError("Supply a valid new profile name")
    for token in list(_plans):
        if _plans[token]["expires"] < time.monotonic():
            del _plans[token]
    if len(_plans) >= 100:
        raise ToolError("Too many pending launches")
    token = secrets.token_hex(8)
    plan = {
        "browser": key,
        "profile": target["name"] if target else profile.strip(),
        "requested_profile": profile.strip(),
        "target": target,
        "guest": guest,
        "url": url,
        "new_tab": new_tab,
        "create_required": not guest and target is None,
        "root": str(roots()[key].resolve()),
        "expires": time.monotonic() + 120,
    }
    _plans[token] = plan
    return {
        "plan_id": token,
        "status": "PROFILE_NOT_FOUND" if plan["create_required"] else "ready",
        **{k: v for k, v in plan.items() if k not in {"expires", "root"}},
        "expires_in_seconds": 120,
        "available_profiles": inventory(key)[0] if not guest and target is None else [],
    }


def preview(token):
    plan = _plans.get(token)
    if not plan or plan["expires"] < time.monotonic():
        raise ToolError("Launch plan missing or expired")
    return {"plan_id": token, **{k: v for k, v in plan.items() if k not in {"expires", "root"}}}


def executable(key):
    binary = (
        (
            shutil.which("brave-browser-stable")
            or shutil.which("brave-browser")
            or "/opt/brave.com/brave/brave"
        )
        if key == "brave"
        else shutil.which("google-chrome")
    )
    if not binary or not Path(binary).is_file():
        raise ToolError(f"{key} executable unavailable")
    return str(binary)


def _spawn(key, root, target=None, guest=False, url="", *, new_tab=False):
    command = [
        executable(key),
        f"--user-data-dir={root}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if not new_tab:
        command.append("--new-window")
    command.append("--guest" if guest else f"--profile-directory={target['directory']}")
    if url or new_tab:
        # A URL without --new-window asks Chromium to add a tab in this profile.
        command.append(url or "about:blank")
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def create_profile(key, name, url=""):
    root = roots()[key].resolve()
    executable(key)
    directory = "RAUL-" + secrets.token_hex(8)
    path = root / directory
    # Seed only a never-opened directory; existing Preferences/Local State are never edited.
    path.mkdir(mode=0o700)
    fd = os.open(path / "Preferences", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump({"profile": {"name": name, "using_default_name": False}}, stream)
    target = {
        "id": profile_key(key, root, directory),
        "browser": key,
        "name": name,
        "directory": directory,
        "available": True,
    }
    _spawn(key, root, target, url=url)
    try:
        result = subprocess.run(
            ["/usr/bin/python3", str(Path(__file__).with_name("profile_ui.py"))],
            input=json.dumps(
                {"browser": key, "root": str(root), "name": name, "directory": directory}
            ),
            capture_output=True,
            text=True,
            timeout=25,
            check=True,
        )
        reply = json.loads(result.stdout)
        if not reply.get("verified"):
            raise ValueError(reply.get("error", "not verified"))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ToolError(
            f"Creation outcome unknown for {target['id']}; inspect profiles before retrying"
        ) from exc
    current, _ = inventory(key)
    if target not in current:
        raise ToolError("Created profile metadata could not be verified")
    return target


def launch(token):
    preview(token)
    plan = _plans.pop(token)
    key = plan["browser"]
    if str(roots()[key].resolve()) != plan["root"]:
        raise ToolError("Browser data root changed; prepare again")
    target = plan["target"]
    if plan["new_tab"] and plan["create_required"]:
        raise ToolError("Profile not found; a tab request cannot create a profile")
    if plan["create_required"]:
        if resolve(key, plan["profile"]) is not None:
            raise ToolError("Profile appeared after preview; prepare again")
        target = create_profile(key, plan["profile"], plan["url"])
    elif not plan["guest"]:
        current = resolve(key, target["id"])
        if current != target:
            raise ToolError("Profile changed after preview; prepare again")
    if not plan["create_required"]:
        _spawn(key, plan["root"], target, plan["guest"], plan["url"], new_tab=plan["new_tab"])
    label = "Guest" if plan["guest"] else target["name"]
    return json.dumps(
        {
            "browser": key,
            "profile": label,
            "profile_id": target["id"] if target else None,
            "status": "launch_requested",
            "created": plan["create_required"],
            "requested_profile": plan["requested_profile"],
            "url": plan["url"],
            "new_tab": plan["new_tab"],
        }
    )
