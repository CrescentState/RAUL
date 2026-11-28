"""Disposable real Chrome/Brave profile and Guest launch/creation check."""

import json
import os
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

from raul.browser import profiles
from raul.config import RaulConfig
from raul.core.agent import Agent
from raul.safety.permissions import PermissionManager
from raul.tools import browser_launch
from raul.tools.registry import ToolRegistry


class NoModel:
    def decide(self, *_):
        raise AssertionError("Explicit command reached the model")


def command_agent():
    registry = ToolRegistry()
    registry.register_all([browser_launch.prepare_open, browser_launch.open_browser])
    return Agent(
        RaulConfig(persona_file=Path("/missing")),
        NoModel(),
        registry,
        PermissionManager(lambda *_: (_ for _ in ()).throw(AssertionError("Approval prompt"))),
    )


def main():
    for key, binary in [
        ("brave", "/opt/brave.com/brave/brave"),
        ("chrome", "/opt/google/chrome/chrome"),
    ]:
        with tempfile.TemporaryDirectory(
            prefix="raul-profile-smoke-", ignore_cleanup_errors=True
        ) as folder:
            data = Path(folder)
            root = data / "browser"
            (root / "Default").mkdir(parents=True)
            (root / "Default/Preferences").write_text(
                json.dumps({"profile": {"name": "Personal", "using_default_name": False}})
            )
            wrapper = data / "browser-wrapper"
            wrapper.write_text(
                "#!/bin/sh\nexec "
                + shlex.quote(binary)
                + ' --no-sandbox --force-renderer-accessibility "$@"\n'
            )
            wrapper.chmod(0o700)
            with tempfile.TemporaryFile() as output:
                process = subprocess.Popen(
                    [
                        str(wrapper),
                        f"--user-data-dir={root}",
                        "--profile-directory=Default",
                        "--no-first-run",
                        "--remote-debugging-port=0",
                        "about:blank",
                    ],
                    stdout=output,
                    stderr=output,
                    env={**os.environ, "XDG_CONFIG_HOME": str(data / "config")},
                )
                original_roots, original_executable = profiles.roots, profiles.executable
                try:
                    profiles.configure(
                        {"browser": "com.brave.Browser.desktop", "chrome": "google-chrome.desktop"},
                        data,
                    )
                    profiles.roots = lambda root=root: {"brave": root, "chrome": root}
                    profiles.executable = lambda _, wrapper=wrapper: str(wrapper)
                    for _ in range(40):
                        try:
                            if profiles.resolve(key, "Personal"):
                                break
                        except Exception:
                            pass
                        time.sleep(0.25)
                    time.sleep(2)
                    agent = command_agent()
                    response = agent.respond(f"Open Personal profile in {key}")
                    assert response.tool_events[-1].ok, response.text
                    result = json.loads(response.tool_events[-1].result)
                    assert result["profile"] == "Personal"
                    port, endpoint = (root / "DevToolsActivePort").read_text().splitlines()[:2]
                    with httpx.Client(
                        base_url=f"http://127.0.0.1:{port}", trust_env=False
                    ) as client:

                        def pages():
                            return [
                                t for t in client.get("/json/list").json() if t["type"] == "page"
                            ]

                        def settled_pages():
                            previous, stable = set(), 0
                            for _ in range(100):
                                current = pages()
                                ids = {t["id"] for t in current}
                                stable = stable + 1 if ids == previous else 0
                                if stable >= 5:
                                    return current
                                previous = ids
                                time.sleep(0.2)
                            raise AssertionError("Browser tabs did not settle")

                        def window_ids(targets, port=port, endpoint=endpoint):
                            result = set()
                            for target in targets:
                                reply = subprocess.run(
                                    ["node", str(Path(__file__).with_name("browser-cdp.mjs"))],
                                    input=json.dumps(
                                        {
                                            "ws": f"ws://127.0.0.1:{port}{endpoint}",
                                            "method": "Browser.getWindowForTarget",
                                            "params": {"targetId": target["id"]},
                                        }
                                    ),
                                    text=True,
                                    capture_output=True,
                                    check=True,
                                    timeout=10,
                                )
                                result.add(json.loads(reply.stdout)["windowId"])
                            return result

                        before = settled_pages()
                        windows = window_ids(before)
                        response = agent.respond(f"Open a tab in Personal profile in {key}")
                        assert response.tool_events[-1].ok, response.text
                        for _ in range(40):
                            after = pages()
                            if len(after) == len(before) + 1:
                                break
                            time.sleep(0.1)
                        after = settled_pages()
                        assert len(after) == len(before) + 1, (
                            "Tab request did not add exactly one tab"
                        )
                        after_windows = window_ids(after)
                        assert after_windows == windows, (
                            f"Tab request opened a window: {windows} -> {after_windows}"
                        )
                        assert {t["id"] for t in before} < {t["id"] for t in after}
                    selected = profiles.resolve(key, "Personal")
                    profiles.save_alias(key, "Work", selected["id"])
                    assert profiles.resolve(key, "Work") == selected
                    proposal = profiles.prepare(key, "Study", url="about:blank")
                    assert proposal["create_required"]
                    response = agent.respond(
                        f"Create Study profile in {key} then open a tab in Study profile in {key}"
                    )
                    assert response.tool_events[-1].ok, response.text
                    result = json.loads(response.tool_events[-1].result)
                    assert result["profile"] == "Study" and profiles.resolve(key, "Study")
                    # Guest is a real distinct mode; check only this browser process.
                    response = agent.respond(f"Open guest browser in {key} and open about:blank")
                    assert response.tool_events[-1].ok, response.text
                    time.sleep(1)
                    start = (
                        Path(f"/proc/{process.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
                    )
                    helper = Path(__file__).resolve().parents[2] / "raul/browser/guest.py"
                    reply = subprocess.run(
                        ["/usr/bin/python3", str(helper)],
                        input=json.dumps(
                            {"action": "list", "session": f"guest-{process.pid}-{start}"}
                        ),
                        text=True,
                        capture_output=True,
                        check=True,
                    )
                    observed = json.loads(reply.stdout)
                    assert observed.get("windows"), observed
                    print(
                        f"PASS {key}: named window/tab launch, unchanged windows, "
                        "alias, creation, Guest",
                        flush=True,
                    )
                finally:
                    profiles.roots, profiles.executable = original_roots, original_executable
                    process.terminate()
                    try:
                        process.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)


if __name__ == "__main__":
    main()
