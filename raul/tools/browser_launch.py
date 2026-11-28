"""Profile discovery, explicit aliasing, and single-use launch plans."""

import json

from ..browser import profiles as service
from ..safety.permissions import Tier
from . import browser as control
from .registry import ToolError, tool


@tool(
    "browser.profiles",
    description=(
        "List available named Chrome/Brave profiles, including closed ones. "
        "Names/IDs are authoritative; do not guess aliases."
    ),
    writes=False,
)
def profiles(browser: str = "") -> str:
    rows = []
    warnings = []
    for key in [browser] if browser else ["brave", "chrome"]:
        try:
            items, _ = service.inventory(key)
            rows.extend(items)
        except ToolError as exc:
            warnings.append(str(exc))
    clients = control._bridge.connected() if control._bridge else []
    for row in rows:
        row["connection"] = (
            "connected"
            if any(c.get("profile_id") == row["id"] for c in clients)
            else "not_connected"
        )
    return json.dumps({"profiles": rows, "warnings": warnings, "aliases": service.aliases()})


@tool(
    "browser.profile_alias",
    tier=Tier.CONFIRM,
    description=(
        "Save an owner-confirmed alias for an exact profile ID or unambiguous name. "
        "which actual profile before assigning."
    ),
)
def profile_alias(browser: str, alias: str, profile_id: str) -> str:
    return service.save_alias(browser, alias, profile_id)


def validate_open(browser, profile="", guest=False, url="", new_tab=False):
    return service.validate_launch_arguments(browser, profile, guest, url, new_tab)


@tool(
    "browser.prepare_open",
    validator=validate_open,
    description=(
        "Prepare a named-profile or Guest launch, optionally opening an "
        "http/https URL. A missing profile returns PROFILE_NOT_FOUND and a "
        "create-and-launch plan; execute creation only when explicitly requested or selected. "
        "Never drop requested profile/Guest modifiers."
        " Set new_tab=true for a tab in an existing profile; "
        "missing tab targets cannot create profiles."
    ),
    writes=False,
)
def prepare_open(
    browser: str, profile: str = "", guest: bool = False, url: str = "", new_tab: bool = False
) -> str:
    return json.dumps(service.prepare(browser, profile, guest, url, new_tab=new_tab))


@tool(
    "browser.open",
    tier=Tier.CONFIRM,
    description=(
        "Execute a fresh browser.prepare_open plan authorized by the owner's launch or "
        "profile-creation request. Never invent a plan ID."
    ),
)
def open_browser(plan_id: str) -> str:
    return service.launch(plan_id)
