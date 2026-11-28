"""Render or explore the real TUI with fixtures; never access personal data/tools."""

import argparse
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from raul.core.agent import AgentResult
from raul.core.responses import tool_response
from raul.tui.app import Composer, RaulApp

PROFILES = {
    "profiles": [
        {
            "id": "chrome:fixture:Default",
            "browser": "chrome",
            "name": "Work",
            "available": True,
            "connection": "connected",
        },
        {
            "id": "chrome:fixture:Profile 1",
            "browser": "chrome",
            "name": "Personal",
            "available": True,
            "connection": "connected",
        },
        {
            "id": "brave:fixture:Default",
            "browser": "brave",
            "name": "Professional",
            "available": True,
            "connection": "not_connected",
        },
    ],
    "warnings": [],
    "aliases": {},
}


class FixtureWorker:
    def __init__(self, emit, **_kwargs):
        self.emit = emit
        self.thread = SimpleNamespace(is_alive=lambda: False)

    def start(self):
        self.emit(
            "status",
            {"model": "Ready (fixture)", "archive": "Unlocked (fixture)", "browser": "Demo data"},
        )
        self.emit("ready", None)

    def submit(self, kind, value):
        if kind == "inspect":
            self.emit(
                "inspection",
                (
                    value,
                    PROFILES
                    if value == "profiles"
                    else {"windows": [], "tools": [], "warnings": ["Demonstration data only."]},
                ),
            )
        else:
            text = tool_response("browser.profiles", json.dumps(PROFILES))
            self.emit("text", text)
            self.emit("result", AgentResult(text))
        self.emit("idle", None)
        return True

    def request_stop(self):
        self.emit("notice", "Fixture only; no action is running.")

    def close(self):
        self.emit("closed", None)


async def capture(directory):
    directory.mkdir(parents=True, exist_ok=True)
    app = RaulApp(worker_factory=FixtureWorker)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        app.action_refresh()
        await pilot.pause()
        composer = app.query_one(Composer)
        composer.load_text("Which profiles are available?")
        await pilot.press("enter")
        await pilot.pause()
        app.save_screenshot("tui-wide.svg", str(directory))
        await pilot.resize_terminal(80, 24)
        await pilot.pause()
        app.save_screenshot("tui-narrow.svg", str(directory))
        await pilot.press("f3")
        await pilot.pause()
        app.save_screenshot("tui-explorer.svg", str(directory))
        assert not app.query_one("#conversation").display
        assert app.query_one("#explorer").display
    print("PASS: wide/narrow rendering, keyboard submission, explorer, and clean exit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("/tmp/raul-tui-smoke"))
    args = parser.parse_args()
    if args.interactive:
        RaulApp(worker_factory=FixtureWorker).run()
    else:
        asyncio.run(capture(args.output))


if __name__ == "__main__":
    main()
