import json

import pytest

from raul.browser.guest import guest_mode
from raul.browser.native import handshake
from raul.browser.setup import extension_id, install


def test_native_connection_is_bound_to_extension_and_parent_browser(tmp_path):
    token = tmp_path / "token"
    token.write_text("a" * 40)
    config = {"extension_id": "trusted", "token_file": str(token)}
    assert handshake(
        config, "chrome-extension://trusted/", {"action": "connect"}, "/opt/brave.com/brave/brave"
    ) == {"token": "a" * 40, "browser": "Brave"}
    assert (
        handshake(
            config,
            "chrome-extension://trusted/",
            {"action": "connect"},
            "/opt/google/chrome/chrome",
        )["browser"]
        == "Chrome"
    )
    for origin, executable, request in [
        ("chrome-extension://other/", "/opt/google/chrome/chrome", {"action": "connect"}),
        ("chrome-extension://trusted/", "/usr/bin/python", {"action": "connect"}),
        ("chrome-extension://trusted/", "/opt/google/chrome/chrome", {"action": "close"}),
    ]:
        with pytest.raises(ValueError):
            handshake(config, origin, request, executable)


def test_extension_identity_is_stable():
    identity = extension_id(b"public-key")
    assert len(identity) == 32
    assert set(identity) <= set("abcdefghijklmnop")
    assert identity == extension_id(b"public-key")
    assert identity != extension_id(b"another-key")


@pytest.mark.parametrize(
    "buttons,expected",
    [
        (["Guest"], True),
        (["To delete Guest mode history, close all Guest windows."], True),
        (["Guest", "Incognito (2)"], False),
        (["Private"], False),
        (["Profile: Guest work"], False),
        (["You"], False),
    ],
)
def test_guest_classification_requires_trusted_exact_control(buttons, expected):
    assert guest_mode(buttons) is expected


def test_policy_conflict_preflight_changes_nothing(tmp_path, monkeypatch):
    import os

    policies = tmp_path / "policies"
    policies.mkdir()
    other = policies / "company.json"
    other.write_text(json.dumps({"ExtensionSettings": {"*": {"installation_mode": "blocked"}}}))
    target = tmp_path / "native.json"
    (tmp_path / "install.json").write_text(
        json.dumps(
            {
                "uid": os.getuid(),
                "files": {str(target): "new"},
                "policies": {str(policies / "raul.json"): "{}"},
            }
        )
    )
    with pytest.raises(ValueError, match="conflicts"):
        install(tmp_path)
    assert not target.exists()
    assert "ExtensionSettings" in other.read_text()


def test_missing_admin_authentication_changes_no_files(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    from raul.browser import setup as browser_setup

    target = tmp_path / "native.json"
    (tmp_path / "install.json").write_text(
        json.dumps(
            {
                "uid": os.getuid(),
                "files": {str(target): "new"},
                "policies": {},
            }
        )
    )
    monkeypatch.setattr(
        browser_setup.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=1)
    )
    with pytest.raises(PermissionError, match="sudo -v"):
        install(tmp_path)
    assert not target.exists()


def test_browser_profile_name_uses_matching_storage_not_last_used(tmp_path):
    from raul.browser.native import profile_name

    marker = "83ff2ce6-187e-4615-8c42-08aaa5539ccd"
    cache = {"Default": {"name": "Personal"}, "Profile 1": {"name": "Professional"}}
    (tmp_path / "Local State").write_text(
        json.dumps({"profile": {"last_used": "Default", "info_cache": cache}})
    )
    store = tmp_path / "Profile 1/Local Extension Settings/trusted"
    store.mkdir(parents=True)
    (store / "000001.log").write_bytes(b"profileId\x00" + marker.encode())
    assert profile_name(tmp_path, "trusted", marker) == "Professional"
    cache["Profile 1"]["name"] = "Research"
    (tmp_path / "Local State").write_text(json.dumps({"profile": {"info_cache": cache}}))
    assert profile_name(tmp_path, "trusted", marker) == "Research"
    other = tmp_path / "Default/Local Extension Settings/trusted"
    other.mkdir(parents=True)
    (other / "000002.log").write_bytes(marker.encode())
    assert profile_name(tmp_path, "trusted", marker) is None


def test_profile_name_does_not_guess_when_marker_is_missing(tmp_path):
    from raul.browser.native import profile_name

    (tmp_path / "Local State").write_text(
        json.dumps({"profile": {"info_cache": {"Default": {"name": "Personal"}}}})
    )
    assert profile_name(tmp_path, "trusted", "83ff2ce6-187e-4615-8c42-08aaa5539ccd") is None


def test_profile_resolver_handles_chromium_rewritten_command_line(tmp_path, monkeypatch):
    from pathlib import Path

    from raul.browser import native as browser_native

    marker = "83ff2ce6-187e-4615-8c42-08aaa5539ccd"
    data = tmp_path / "browser data"
    data.mkdir()
    (data / "Local State").write_text(
        json.dumps({"profile": {"info_cache": {"Profile 1": {"name": "Professional"}}}})
    )
    store = data / "Profile 1/Local Extension Settings/trusted"
    store.mkdir(parents=True)
    (store / "000001.log").write_bytes(marker.encode())
    command = tmp_path / "cmdline"
    command.write_bytes(
        f'/opt/brave.com/brave/brave --user-data-dir="{data}" --headless\0'.encode()
    )
    monkeypatch.setattr(
        browser_native, "Path", lambda raw: command if str(raw) == "/proc/99/cmdline" else Path(raw)
    )
    monkeypatch.setattr(browser_native.os, "readlink", lambda _: "/opt/brave.com/brave/brave")
    assert browser_native.resolve_profile("trusted", marker, 99, []) == "Professional"
