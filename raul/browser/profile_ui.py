"""Read-only verification of a new profile's browser-owned toolbar name."""

import json
import os
import shlex
import sys
import time
from pathlib import Path


def controls(node, depth=0):
    if node is None or depth > 15:
        return
    node.clear_cache()
    role = node.get_role_name()
    if role.startswith("document") or role == "embedded":
        return
    yield node
    for i in range(min(node.get_child_count(), 200)):
        yield from controls(node.get_child_at_index(i), depth + 1)


def verify(command):
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    root = Path(command["root"]).resolve()
    expected = "Brave Browser" if command["browser"] == "brave" else "Google Chrome"
    default = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / (
        "BraveSoftware/Brave-Browser" if command["browser"] == "brave" else "google-chrome"
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        desktop = Atspi.get_desktop(0)
        if desktop is None:
            raise ValueError("Desktop accessibility unavailable")
        for i in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(i)
            try:
                if app is None or app.get_name() != expected:
                    continue
                argv = (
                    Path(f"/proc/{app.get_process_id()}/cmdline")
                    .read_bytes()
                    .decode()
                    .rstrip("\0")
                    .split("\0")
                )
                if len(argv) == 1:
                    argv = shlex.split(argv[0])
                directory = next(
                    (arg.split("=", 1)[1] for arg in argv if arg.startswith("--user-data-dir=")),
                    str(default),
                )
                if Path(directory).resolve() != root:
                    continue
                directory = command.get("directory")
                if directory and Path(directory).name == directory:
                    target = root / directory
                    preferences = json.loads((target / "Preferences").read_text())
                    opened = any(
                        Path(os.readlink(fd)).resolve() == (target / "History").resolve()
                        for fd in Path(f"/proc/{app.get_process_id()}/fd").iterdir()
                        if fd.exists()
                    )
                    if opened and preferences.get("profile", {}).get("name") == command["name"]:
                        return {"verified": True, "method": "browser-opened-profile-database"}
                for node in controls(app):
                    if node.get_role_name() == "button" and node.get_name() in {
                        command["name"],
                        f"Profile: {command['name']}",
                    }:
                        return {"verified": True}
            except Exception:
                continue
        time.sleep(0.2)
    raise ValueError("New profile toolbar name not observed; inspect browser before retrying")


if __name__ == "__main__":
    try:
        print(json.dumps(verify(json.load(sys.stdin))))
    except Exception as exc:
        print(json.dumps({"verified": False, "error": str(exc)}))
