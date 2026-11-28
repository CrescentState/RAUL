"""50-case regression (--live measures the model); all tools are simulated."""

import argparse
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from raul.config import RaulConfig
from raul.core import prompt as prompt_module
from raul.core.actions import Action
from raul.core.agent import Agent
from raul.core.llm import LLMClient
from raul.safety.audit import AuditLog
from raul.safety.permissions import PermissionManager
from raul.tools import build_registry

# Distinct phrasings, expected semantic action, and required argument subset.
CASES = []
for tool, prompts, args in [
    (
        "clock.now",
        [
            "What time is it?",
            "Tell me the date",
            "What is the current local time?",
            "Which day is today?",
            "Give me the time now",
        ],
        {},
    ),
    (
        "notes.read",
        [
            "Read my notes",
            "Show my recent notes",
            "What notes have I saved?",
            "List my latest notes",
            "Retrieve my notes",
        ],
        {},
    ),
    (
        "notes.append",
        [
            "Save a note: dentist",
            "Write down dentist",
            "Add dentist to my notes",
            "Remember in a note: dentist",
            "Make a note saying dentist",
        ],
        {"text": "dentist"},
    ),
    (
        "timers.set",
        [
            "Set a 60 second timer",
            "Start a timer for one minute",
            "Count down sixty seconds",
            "Remind me in 60 seconds",
            "Create a one minute timer",
        ],
        {"seconds": 60},
    ),
    (
        "system.open_app",
        ["open brave", "Open the browser.", "please open chrome", "Open Brave!", "Open Chrome."],
        {},
    ),
    (
        "system.brightness",
        [
            "Set brightness to 40 percent",
            "Make screen brightness 40%",
            "Change display brightness to forty percent",
            "Use 40 percent screen brightness",
            "Adjust screen brightness to 40",
        ],
        {"percent": 40},
    ),
    (
        "system.volume",
        [
            "Increase volume by 5 percent",
            "Turn volume up 5%",
            "Raise audio by five percent",
            "Add five percent to volume",
            "Adjust volume upward by 5 percent",
        ],
        {"delta": 5},
    ),
    (
        "browser.list",
        [
            "List browser tabs",
            "Show all browser windows",
            "Which tabs are open?",
            "List my Chrome and Brave windows",
            "Show tabs and profile names",
        ],
        {},
    ),
    (
        "browser.prepare_close",
        [
            "close brave",
            "close all browsers",
            "close the YouTube tab in Brave",
            "close the window containing Gmail",
            "close all tabs in Brave",
        ],
        {},
    ),
    (
        "answer",
        [
            "Hello Raul",
            "Thank you",
            "Explain what you can do",
            "Tell me a short joke",
            "Good morning",
        ],
        {},
    ),
]:
    for prompt in prompts:
        CASES.append({"prompt": prompt, "tool": tool, "args": args})


class Scripted:
    """Deterministic plumbing check, explicitly not an LLM accuracy measurement."""

    def __init__(self, case):
        self.case, self.called = case, False

    def decide(self, messages):
        if self.called or self.case["tool"] == "answer":
            return Action(action="answer")
        self.called = True
        return Action(action="tool", tool=self.case["tool"], args=self.case["args"])

    def stream_text(self, messages, **kwargs):
        yield "Simulated response."

    def token_count(self, messages):
        return 0

    def context_capacity(self):
        return 8192


class FirstAction:
    """Measure live first-action selection; unscored continuation is simulated."""

    def __init__(self, client):
        self.client, self.called = client, False
        self.first_action = None

    def decide(self, messages):
        if self.called:
            return Action(action="answer")
        self.called = True
        self.first_action = self.client.decide(messages)
        return self.first_action

    def stream_text(self, messages, **kwargs):
        yield "Evaluation continuation (simulated)."

    def token_count(self, messages):
        return self.client.token_count(messages)

    def context_capacity(self):
        return self.client.context_capacity()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    opts = parser.parse_args()
    outcomes = []
    with tempfile.TemporaryDirectory(prefix="raul-tool-eval-") as folder:
        config = RaulConfig(persona_file=Path(folder) / "persona.md")
        config.paths.notes_dir = Path(folder) / "notes"
        live = LLMClient(config.llm) if opts.live else None
        frozen_clock = patch(
            "raul.core.prompt._context", return_value=prompt_module._context(config)
        )
        frozen_clock.start()
        try:
            if live and not live.health():
                print(
                    json.dumps({"mode": "model-backed", "status": "server unavailable", "cases": 0})
                )
                return 2
            for index, case in enumerate(CASES):
                registry = build_registry(config)
                calls = []
                for name in registry.names():
                    registered = registry.get(name)

                    def simulated(_tool_name=name, _calls=calls, **args):
                        _calls.append((_tool_name, args))
                        if _tool_name == "browser.prepare_close":
                            return json.dumps({"plan_id": "simulation-only"})
                        if _tool_name == "browser.close":
                            return json.dumps({"results": [{"closed": [1]}]})
                        if _tool_name == "clock.now":
                            return datetime.now().astimezone().isoformat()
                        if _tool_name == "notes.read":
                            return "- saved note: dentist"
                        if _tool_name == "notes.append":
                            return "Note saved to notes.md."
                        if _tool_name == "timers.set":
                            return f"Timer t1 set for {args['seconds']} seconds."
                        if _tool_name == "browser.list":
                            return json.dumps(
                                {
                                    "windows": [
                                        {
                                            "id": "fixture:w:1",
                                            "browser": "Brave",
                                            "profile": "Personal",
                                            "tabs": [
                                                {
                                                    "key": "fixture:t:1",
                                                    "title": "YouTube",
                                                    "url": "https://www.youtube.com/",
                                                }
                                            ],
                                        },
                                        {
                                            "id": "fixture:w:2",
                                            "browser": "Brave",
                                            "profile": "Work",
                                            "tabs": [
                                                {
                                                    "key": "fixture:t:2",
                                                    "title": "Gmail",
                                                    "url": "https://mail.google.com/",
                                                }
                                            ],
                                        },
                                    ]
                                }
                            )
                        return f"{_tool_name} completed successfully."

                    registered.func = simulated
                    registered.validator = None  # Simulated tools have no desktop dependencies.
                model = FirstAction(live) if live else Scripted(case)
                audit = AuditLog(Path(folder) / f"case-{index}.jsonl")
                agent = Agent(
                    config,
                    model,
                    registry,
                    PermissionManager(lambda *_: True),
                    audit=audit,
                )
                try:
                    result = agent.respond(case["prompt"])
                    if case["tool"] == "answer":
                        correct = not calls and bool(result.text)
                    else:
                        correct = (
                            bool(calls)
                            and calls[0][0] == case["tool"]
                            and all(calls[0][1].get(k) == v for k, v in case["args"].items())
                        )
                    outcomes.append({"prompt": case["prompt"], "correct": correct})
                except Exception as exc:
                    outcomes.append({"prompt": case["prompt"], "correct": False, "error": str(exc)})
                decisions = (
                    [
                        json.loads(line)
                        for line in audit.path.read_text().splitlines()
                        if json.loads(line).get("event") == "decision"
                    ]
                    if audit.path.exists()
                    else []
                )
                route = decisions[0]["routing_source"] if decisions else "unavailable"
                first = getattr(model, "first_action", None)
                actual = (
                    first.model_dump()
                    if route == "model" and first is not None
                    else {"action": "tool", "tool": calls[0][0], "args": calls[0][1]}
                    if calls
                    else {"action": "answer", "tool": "", "args": {}}
                )
                outcomes[-1].update(
                    expected={
                        "action": "answer" if case["tool"] == "answer" else "tool",
                        "tool": case["tool"],
                        "required_args": case["args"],
                    },
                    actual=actual,
                    routing_source=route,
                )
                if (index + 1) % 10 == 0:
                    print(f"Evaluated {index + 1}/{len(CASES)} cases", file=sys.stderr, flush=True)
        finally:
            frozen_clock.stop()
            if live:
                live.close()
    score = sum(r["correct"] for r in outcomes) / len(outcomes)
    print(
        json.dumps(
            {
                "mode": "model-backed" if opts.live else "scripted plumbing only",
                "cases": len(outcomes),
                "scope": (
                    "integrated first action and arguments; "
                    "follow-up dialogue simulated; fixture clock frozen"
                ),
                "accuracy": score,
                "failures": [r for r in outcomes if not r["correct"]],
                "results": outcomes,
            }
        )
    )
    return 0 if score >= 0.9 else 1


if __name__ == "__main__":
    raise SystemExit(main())
