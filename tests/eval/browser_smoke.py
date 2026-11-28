"""Opt-in real browser smoke; uses a disposable headless Brave profile, never personal data."""

import argparse
import json
import os
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

from raul.browser.bridge import BrowserBridge
from raul.browser.setup import extension_id
from raul.tools import browser

root = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("--automatic-bundle", type=Path)
args = parser.parse_args()
source = (
    args.automatic_bundle / "extension" if args.automatic_bundle else root / "browser-extension"
)
source = source.resolve()
credential = secrets.token_urlsafe(32)
bridge = BrowserBridge(credential, port=0, include_guest=False)
bridge.start()
bridge_port = bridge.server.server_address[1]
browser.configure(bridge)
try:
    with tempfile.TemporaryDirectory(prefix="raul-extension-smoke-") as profile:
        original_source = source
        source = Path(profile) / "extension"
        shutil.copytree(original_source, source)
        background = source / "background.js"
        background.write_text(
            background.read_text().replace("127.0.0.1:8765", f"127.0.0.1:{bridge_port}")
        )
        manifest_data = json.loads((source / "manifest.json").read_text())
        manifest_data["host_permissions"] = ["http://127.0.0.1/*"]
        (source / "manifest.json").write_text(json.dumps(manifest_data))
        if args.automatic_bundle:
            staged = json.loads((args.automatic_bundle / "install.json").read_text())
            extension_manifest = json.loads((source / "manifest.json").read_text())
            extension_manifest.pop("key", None)
            extension_manifest.pop("update_url", None)
            (source / "manifest.json").write_text(json.dumps(extension_manifest))
            test_identity = extension_id(str(source).encode())
            manifest = next(
                value
                for key, value in staged["files"].items()
                if key.endswith("org.raul.browser.json")
            )
            native_config = Path(profile) / "native.json"
            token_file = Path(profile) / "test-token"
            token_file.write_text(credential)
            native_config.write_text(
                json.dumps({"extension_id": test_identity, "token_file": str(token_file)})
            )
            launcher = Path(profile) / "native-host"
            launcher.write_text(
                "#!/bin/sh\nexec "
                + " ".join(
                    shlex.quote(str(v))
                    for v in (sys.executable, root / "raul/browser/native.py", native_config)
                )
                + ' "$@"\n'
            )
            launcher.chmod(0o700)
            manifest = json.loads(manifest)
            manifest["path"] = str(launcher)
            manifest["allowed_origins"] = [f"chrome-extension://{test_identity}/"]
            manifest = json.dumps(manifest)
            native_dir = Path(profile) / "NativeMessagingHosts"
            native_dir.mkdir()
            (native_dir / "org.raul.browser.json").write_text(manifest)
            xdg = Path(profile) / "config"
            native_dir = xdg / "BraveSoftware/Brave-Browser/NativeMessagingHosts"
            native_dir.mkdir(parents=True)
            (native_dir / "org.raul.browser.json").write_text(manifest)
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen(
                [
                    "/opt/brave.com/brave/brave",
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--remote-debugging-port=0",
                    f"--user-data-dir={profile}",
                    f"--disable-extensions-except={source}",
                    f"--load-extension={source}",
                    "about:blank",
                ],
                stdout=output,
                stderr=output,
                env={
                    **os.environ,
                    **({"XDG_CONFIG_HOME": str(xdg)} if args.automatic_bundle else {}),
                },
            )
            try:
                port_file = Path(profile) / "DevToolsActivePort"
                for _ in range(100):
                    if port_file.exists():
                        break
                    if process.poll() is not None:
                        raise RuntimeError("Isolated Brave exited before startup")
                    time.sleep(0.1)
                port = int(port_file.read_text().splitlines()[0])
                client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False)

                def evaluate(expression, wait=False):
                    for _ in range(100):
                        targets = client.get("/json/list").json()
                        workers = [
                            t
                            for t in targets
                            if t["type"] == "service_worker" and t["url"].endswith("/background.js")
                        ]
                        if workers:
                            break
                        time.sleep(0.1)
                    assert workers, "Extension background worker did not load"
                    result = subprocess.run(
                        ["node", str(Path(__file__).with_name("browser-cdp.mjs"))],
                        input=json.dumps(
                            {
                                "ws": workers[0]["webSocketDebuggerUrl"],
                                "expression": expression,
                                "awaitPromise": wait,
                            }
                        ),
                        text=True,
                        check=True,
                        timeout=10,
                        capture_output=True,
                    )
                    print(result.stdout, flush=True)
                    return json.loads(result.stdout).get("result", {}).get("value")

                if args.automatic_bundle:
                    local_state = Path(profile) / "Local State"
                    state = json.loads(local_state.read_text()) if local_state.exists() else {}
                    state.setdefault("profile", {}).setdefault("info_cache", {}).setdefault(
                        "Default", {}
                    )["name"] = "RAUL Named Profile"
                    local_state.write_text(json.dumps(state))
                if not args.automatic_bundle:
                    evaluate(
                        "chrome.storage.local.set("
                        + json.dumps(
                            {
                                "token": bridge.token,
                                "browser": "Brave",
                                "profile": "Isolated smoke",
                            }
                        )
                        + ")"
                    )
                for _ in range(100):
                    if bridge.connected() and (
                        not args.automatic_bundle
                        or bridge.connected()[0]["profile"] != "Unnamed profile"
                    ):
                        break
                    time.sleep(0.1)
                if args.automatic_bundle and not bridge.connected():
                    evaluate(
                        "chrome.runtime.sendNativeMessage('org.raul.browser',{action:'connect'})"
                        ".then(r=>({error:r.error,browser:r.browser,credential:!!r.token}))"
                        ".catch(e=>({error:e.message}))",
                        True,
                    )
                assert bridge.connected(), "Extension did not pair with loopback bridge"
                if args.automatic_bundle:
                    state = json.loads((Path(profile) / "Local State").read_text())
                    expected = state["profile"]["info_cache"]["Default"]["name"]
                    assert bridge.connected()[0]["profile"] == expected, bridge.connected()
                    from raul.browser.profiles import profile_key

                    assert bridge.connected()[0]["profile_id"] == profile_key(
                        "brave", Path(profile), "Default"
                    )
                    print(
                        "PASS: browser-provided profile name matched the connected profile.",
                        flush=True,
                    )
                evaluate(
                    "chrome.windows.create({url:["
                    '"data:text/html,<title>RAUL Smoke One</title>smoke-one",'
                    '"data:text/html,<title>RAUL Smoke Two</title>smoke-two"]})'
                )
                time.sleep(0.3)
                inventory = json.loads(browser.list_tabs())
                assert any(
                    "smoke-one" in tab["url"] for w in inventory["windows"] for tab in w["tabs"]
                )
                plan = json.loads(browser.prepare_close(query="smoke-one"))
                assert plan["tab_count"] == 1
                result = json.loads(browser.close(plan["plan_id"]))
                assert result["results"][0]["closed"]
                after = json.loads(browser.list_tabs())
                tabs = [tab for w in after["windows"] for tab in w["tabs"]]
                assert not any("smoke-one" in tab["url"] for tab in tabs)
                assert any("smoke-two" in tab["url"] for tab in tabs)
                # Moving a tab into a new window must invalidate its old preview.
                selected = json.loads(browser.prepare_close(kind="windows", query="smoke-two"))
                tab_two = next(t for t in tabs if "smoke-two" in t["url"])
                evaluate("chrome.windows.create({tabId:" + str(tab_two["id"]) + "})")
                time.sleep(0.3)
                try:
                    browser.close(selected["plan_id"])
                except Exception as exc:
                    assert "changed" in str(exc)
                else:
                    raise AssertionError("Moved tab was closed from a stale preview")
                latest = json.loads(
                    browser.prepare_close(kind="windows", browser="Brave", latest=True)
                )
                assert latest["tab_count"] == 1
                browser.close(latest["plan_id"])
                after = json.loads(browser.list_tabs())
                assert not any("smoke-two" in t["url"] for w in after["windows"] for t in w["tabs"])

                # A tab created during confirmation must survive a window selection.
                evaluate(
                    "chrome.windows.create({url:"
                    '"data:text/html,<title>RAUL Third</title>smoke-third"})'
                )
                time.sleep(0.3)
                selected = json.loads(browser.prepare_close(kind="windows", query="smoke-third"))
                target_window = selected["windows"][0]["tabs"][0]["windowId"]
                evaluate(
                    "chrome.tabs.create({windowId:"
                    + str(target_window)
                    + ',url:"data:text/html,<title>RAUL Fourth</title>smoke-fourth"})'
                )
                time.sleep(0.3)
                browser.close(selected["plan_id"])
                after = json.loads(browser.list_tabs())
                assert any("smoke-fourth" in t["url"] for w in after["windows"] for t in w["tabs"])
                assert not any(
                    "smoke-third" in t["url"] for w in after["windows"] for t in w["tabs"]
                )
                selected = json.loads(browser.prepare_close(kind="windows", all_matches=True))
                browser.close(selected["plan_id"])
                assert not json.loads(browser.list_tabs())["windows"]
                print(
                    "PASS: real isolated Brave extension pairing, discovery, exact tab close, "
                    "stale/moved refusal, latest-window close, new-tab survival, and close-all."
                )
                client.close()
            except Exception:
                output.seek(0)
                print(output.read().decode(errors="replace")[-3000:], flush=True)
                raise
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
finally:
    browser.configure(None)
    bridge.close()
