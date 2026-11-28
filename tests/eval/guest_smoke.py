"""Opt-in disposable desktop Guest/private checks; never selects normal profiles."""

import json
import subprocess
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[2]
for binary, brand in [
    ("/opt/brave.com/brave/brave", "Brave"),
    ("/opt/google/chrome/chrome", "Chrome"),
]:
    for mode in ["--guest", "--incognito"]:
        with (
            tempfile.TemporaryDirectory(
                prefix="raul-guest-live-", ignore_cleanup_errors=True
            ) as profile,
            tempfile.TemporaryFile() as log,
        ):
            p = subprocess.Popen(
                [
                    binary,
                    f"--user-data-dir={profile}",
                    mode,
                    "--no-sandbox",
                    "--no-first-run",
                    "--disable-gpu",
                    "--force-renderer-accessibility",
                    "about:blank",
                    "data:text/html,<title>RAUL Guest Smoke</title>guest-test",
                ],
                stdout=log,
                stderr=log,
            )
            try:
                time.sleep(2)
                # Request native UI attributes first to populate accessibility.
                command = ["/usr/bin/python3", str(root / "raul/browser/guest.py")]

                def call(body, command=command):
                    r = subprocess.run(
                        command, input=json.dumps(body), text=True, capture_output=True, timeout=30
                    )
                    return json.loads(r.stdout)

                start = Path(f"/proc/{p.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
                result = call({"action": "list", "session": f"guest-{p.pid}-{start}"})
                print(brand, mode, result, flush=True)
                windows = [
                    w
                    for w in result.get("windows", [])
                    if w["session"].startswith(f"guest-{p.pid}-")
                ]
                if mode == "--incognito":
                    assert not windows, "Private window incorrectly included"
                else:
                    assert windows, "Guest not detected"
                    assert len(windows[0]["tabs"]) == 2, windows
                    chosen = windows[0]["tabs"][:1]
                    stale = [{**chosen[0], "title": "not the approved title"}]
                    refused = call(
                        {"action": "close", "session": windows[0]["session"], "tabs": stale}
                    )
                    assert refused.get("error") and not refused.get("closed"), refused
                    closed = call(
                        {"action": "close", "session": windows[0]["session"], "tabs": chosen}
                    )
                    remaining = call({"action": "list", "session": windows[0]["session"]})
                    assert sum(len(w["tabs"]) for w in remaining.get("windows", [])) == 1, remaining
                    assert closed.get("closed"), closed
                    print("Closed exact Guest test tab", flush=True)
            finally:
                p.terminate()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
