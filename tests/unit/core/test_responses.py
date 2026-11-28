import json

import pytest

from raul.core.responses import tool_response


def test_profiles_show_actual_names_and_connection_without_internal_ids():
    payload = {
        "profiles": [
            {
                "browser": "brave",
                "name": name,
                "available": True,
                "connection": status,
                "id": f"brave:internal-hash:{index}",
                "directory": f"Profile {index}",
            }
            for index, (name, status) in enumerate(
                [
                    ("Professional", "connected"),
                    ("Personal", "connected"),
                    ("Work", "connected"),
                    ("Claude", "not_connected"),
                ]
            )
        ],
        "warnings": [],
        "aliases": {},
    }
    result = tool_response("browser.profiles", json.dumps(payload))
    assert result == (
        "Brave has 4 profiles:\n"
        "- Professional — connected to RAUL\n"
        "- Personal — connected to RAUL\n"
        "- Work — connected to RAUL\n"
        "- Claude — not connected to RAUL"
    )
    assert "internal-hash" not in result and "closed" not in result


def test_unavailable_profiles_and_partial_inventory_stay_visible():
    payload = {
        "profiles": [
            {"browser": "brave", "name": "Work", "available": False},
            {"browser": "chrome", "name": "Personal", "available": True},
        ],
        "warnings": ["One browser could not be inspected."],
    }
    result = tool_response("browser.profiles", json.dumps(payload))
    assert "Brave has 1 profile:" in result and "Chrome has 1 profile:" in result
    assert "folder is missing" in result
    assert "One browser could not be inspected." in result


@pytest.mark.parametrize(
    "warnings,expected",
    [
        ([], "No browser profiles were found."),
        (["metadata unreadable"], "I couldn't list browser profiles."),
    ],
)
def test_empty_inventory_does_not_hide_errors(warnings, expected):
    result = tool_response("browser.profiles", json.dumps({"profiles": [], "warnings": warnings}))
    assert result.startswith(expected)
    for warning in warnings:
        assert warning in result


def test_browser_listing_keeps_titles_urls_and_actionable_ids():
    value = {
        "windows": [
            {
                "id": "session:w:1",
                "browser": "Brave",
                "profile": "Work",
                "tabs": [
                    {"key": "session:t:2", "title": "GitHub", "url": "https://github.com"},
                ],
            }
        ],
        "warnings": ["Guest coverage unavailable."],
    }
    result = tool_response("browser.list", json.dumps(value))
    assert "Brave / Work" in result and "GitHub (session:t:2)" in result
    assert "https://github.com" in result and "session:w:1" in result
    assert "Guest coverage unavailable." in result
    assert "unconnected and private windows are excluded" in result
    assert '"windows"' not in result


def test_no_visible_windows_does_not_claim_all_browsers_closed():
    result = tool_response("browser.list", '{"windows": [], "warnings": []}')
    assert "currently visible to RAUL" in result
    assert "closed" not in result


def test_partial_close_error_is_readable_without_claiming_complete_success():
    receipt = {"results": [{"closed": [1], "failed": [{"id": 2, "error": "changed"}]}]}
    result = tool_response(
        "browser.close", "browser.close failed: " + json.dumps(receipt), ok=False
    )
    assert "1 tab was closed" in result and "uncertain" in result
    assert "changed" in result
    assert "Refresh" in result and '"results"' not in result


def test_plain_text_results_and_unstructured_errors_are_preserved():
    assert tool_response("notes.read", "a note") == "a note"
    assert tool_response("browser.open", "Browser disconnected", ok=False) == "Browser disconnected"
    assert tool_response("browser.list", "listed") == "listed"
