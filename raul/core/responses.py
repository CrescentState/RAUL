"""Readable chat responses from authoritative tool results; raw results stay internal."""

import json


def tool_response(name, result, *, ok=True):
    if name not in {"browser.profiles", "browser.list", "browser.open", "browser.close"}:
        return result
    try:
        # Tool failures may wrap the structured receipt in a short error prefix.
        value = json.loads(result[result.index("{") :])
    except (ValueError, TypeError):
        return result
    if not isinstance(value, dict):
        return result
    if not ok:
        if name == "browser.close" and isinstance(value.get("results"), list):
            count = sum(len(r.get("closed", [])) for r in value["results"])
            confirmed = (
                f"I confirmed that {count} tab{' was' if count == 1 else 's were'} closed. "
                if count
                else "I couldn't confirm that any tabs were closed. "
            )
            details = [r["error"] for r in value["results"] if r.get("error")]
            details.extend(
                item["error"]
                for r in value["results"]
                for item in r.get("failed", [])
                if item.get("error")
            )
            return (
                confirmed + "Some closures failed or are uncertain. "
                "Refresh the browser list before trying again."
                + (" Details: " + "; ".join(dict.fromkeys(details)) if details else "")
            )
        return result
    if name == "browser.profiles":
        if "profiles" not in value:
            return result
        lines = []
        groups = {}
        for profile in value["profiles"]:
            groups.setdefault(profile["browser"].title(), []).append(profile)
        for browser, profiles in groups.items():
            lines.append(
                f"{browser} has {len(profiles)} profile{'s' if len(profiles) != 1 else ''}:"
            )
            for profile in profiles:
                status = (
                    "connected to RAUL"
                    if profile.get("connection") == "connected"
                    else "not connected to RAUL"
                )
                if not profile.get("available", True):
                    status = "unavailable; its profile folder is missing"
                lines.append(f"- {profile['name']} — {status}")
        if not lines:
            lines.append(
                "No browser profiles were found."
                if not value.get("warnings")
                else "I couldn't list browser profiles."
            )
        return _with_warnings(lines, value)
    if name == "browser.list":
        if "windows" not in value:
            return result
        windows = value["windows"]
        lines = (
            [f"I can see {len(windows)} browser window{'s' if len(windows) != 1 else ''}:"]
            if windows
            else ["No matching browser windows are currently visible to RAUL."]
        )
        for index, window in enumerate(windows, 1):
            lines.append(
                f"Window {index}: {window['browser']} / {window['profile']} ({window['id']})"
            )
            for tab in window["tabs"]:
                title = tab["title"] or tab["url"] or "Untitled tab"
                lines.append(
                    f"- {title} ({tab['key']})"
                    + (f" — {tab['url']}" if tab["url"] and tab["url"] != title else "")
                )
        lines.append(
            "This covers connected ordinary and Guest windows; "
            "unconnected and private windows are excluded."
        )
        return _with_warnings(lines, value)
    if name == "browser.open":
        label = "Guest" if value["profile"] == "Guest" else repr(value["profile"])
        kind = "tab" if value.get("new_tab") else "window"
        text = f"Requested a new {value['browser'].title()} {kind} in {label}."
        if value.get("created"):
            text = f"Created local profile {value['profile']!r}. " + text
        if value.get("url"):
            text += f" Requested page: {value['url']}"
        return text
    if name == "browser.close":
        count = sum(len(r["closed"]) for r in value["results"])
        return f"Closed {count} tab(s) in connected browser profiles."
    return result


def _with_warnings(lines, value):
    if value.get("warnings"):
        lines.append("Some browser information is unavailable:")
        lines.extend(f"- {warning}" for warning in value["warnings"])
    return "\n".join(lines)
