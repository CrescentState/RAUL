import asyncio
import time
from types import SimpleNamespace

import pytest
from textual.widgets import Button, OptionList

from raul.core.agent import AgentResult
from raul.core.state import Choice, Clarification
from raul.tui.app import Composer, RaulApp
from raul.tui.screens import ChoiceScreen, PasswordScreen


class FakeWorker:
    def __init__(self, emit, **_kwargs):
        self.emit = emit
        self.jobs = []
        self.busy = False
        self.stopped = False
        self.thread = SimpleNamespace(is_alive=lambda: False)

    def start(self):
        self.emit("status", {"model": "Ready", "archive": "Unlocked", "browser": "Bridge ready"})
        self.emit("ready", None)

    def submit(self, kind, value):
        if self.busy:
            return False
        if kind == "inspect":
            self.emit("inspection", (value, {}))
            self.emit("idle", None)
            return True
        self.busy = True
        self.jobs.append((kind, value))
        return True

    def finish(self, result):
        self.emit("result", result)
        self.busy = False
        self.emit("idle", None)

    def request_stop(self):
        self.stopped = True

    def close(self):
        self.stopped = True
        self.emit("closed", None)


def test_composer_submission_and_readable_streaming():
    async def run():
        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            assert app.query_one("#explorer").display
            composer = app.query_one(Composer)
            assert app.query_one("#send", Button).disabled
            composer.load_text("Read my notes")
            await pilot.press("enter")
            await pilot.pause()
            assert app.worker.jobs == [("command", "Read my notes")]
            composer.load_text("draft while busy")
            await pilot.press("enter")
            assert len(app.worker.jobs) == 1
            app.worker.emit("text", "Your notes: ")
            app.worker.emit("text", "review tomorrow")
            app.worker.finish(AgentResult("Your notes: review tomorrow"))
            await pilot.pause()
            assert app.active_reply is None and not app.busy
            assert composer.text == "draft while busy"
            assert any(m.text == "Your notes: review tomorrow" for m in app.query(".message"))
            await pilot.press("f1")
            await pilot.press("escape")
            await pilot.press("ctrl+p")
            from textual.command import CommandPalette

            assert isinstance(app.screen, CommandPalette)
            await pilot.press("escape")
            await pilot.press("f2")
            assert composer.multiline
            composer.load_text("one")
            composer.move_cursor(composer.document.end)
            await pilot.press("enter")
            assert composer.text == "one\n"

    asyncio.run(run())


def test_choices_have_no_default_and_are_submitted_as_structured_ids():
    async def run():
        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            assert not app.query_one("#explorer").display
            app.query_one(Composer).load_text("Open Work profile in Brave")
            await pilot.press("enter")
            choice = Clarification(
                "question",
                "Which profile?",
                (
                    Choice("one", "Professional 1"),
                    Choice("two", "Professional 2"),
                ),
                time.monotonic() + 120,
            )
            app.worker.finish(AgentResult("Which profile?", clarification=choice, status="waiting"))
            await pilot.pause()
            assert isinstance(app.screen, ChoiceScreen)
            assert app.screen.query_one(OptionList).highlighted is None
            await pilot.press("enter")
            assert len(app.worker.jobs) == 1
            await pilot.press("down", "enter")
            await pilot.pause()
            assert app.worker.jobs[-1] == ("choice", ("question", "one"))

    asyncio.run(run())


def test_explorer_selection_never_executes_an_action_and_closing_is_explicit():
    async def run():
        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            app.worker.emit(
                "inspection",
                (
                    "profiles",
                    {
                        "profiles": [
                            {
                                "name": "[red]Work[/red]",
                                "browser": "chrome",
                                "id": "chrome:hash:Default",
                                "available": True,
                                "connection": "not_connected",
                            },
                        ],
                        "warnings": [],
                    },
                ),
            )
            await pilot.pause()
            app.query_one("#items", OptionList).focus()
            await pilot.press("down", "enter")
            await pilot.pause()
            assert not app.worker.jobs
            await pilot.click("#secondary")
            await pilot.pause()
            assert app.worker.jobs == [
                ("command", "Open a tab in chrome:hash:Default profile in chrome")
            ]
            assert app.query_one("#primary", Button).disabled

    asyncio.run(run())


def test_masked_password_is_not_added_to_transcript():
    async def run():
        from queue import Queue

        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test() as pilot:
            await pilot.pause()
            response = Queue()
            app.worker.emit("password", ("Archive passphrase", response))
            await pilot.pause()
            assert isinstance(app.screen, PasswordScreen)
            field = app.screen.query_one("#password")
            assert field.password
            field.value = "secret-test-value"
            await pilot.press("enter")
            await pilot.pause()
            assert response.get_nowait() == "secret-test-value"
            assert all("secret-test-value" not in m.text for m in app.query(".message"))
            assert not app.input_history

    asyncio.run(run())


def test_resize_filter_timer_and_safe_cancellation():
    async def run():
        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await pilot.resize_terminal(80, 24)
            await pilot.pause()
            assert not app.query_one("#explorer").display
            await pilot.press("f3")
            assert app.query_one("#explorer").display
            assert not app.query_one("#conversation").display
            await pilot.press("f3")
            app.query_one(Composer).load_text("Read my notes")
            await pilot.press("enter", "escape")
            assert app.worker.stopped
            app.worker.emit("timer", "TIMER: QA finished.")
            await pilot.pause()
            assert any(m.role == "Timer" and "QA" in m.text for m in app.query(".message"))
            app.worker.finish(AgentResult("Stopped safely", status="cancelled"))
            await pilot.pause()
            assert not app.busy

    asyncio.run(run())


def test_choice_cancellation_never_submits_a_selection():
    async def run():
        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one(Composer).load_text("open Work profile in Brave")
            await pilot.press("enter")
            app.worker.finish(
                AgentResult(
                    "Choose",
                    clarification=Clarification(
                        "q",
                        "Choose profile",
                        (
                            Choice("create", "Create profile"),
                            Choice("existing", "Use existing profile"),
                        ),
                        time.monotonic() + 120,
                    ),
                    status="waiting",
                )
            )
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert app.worker.jobs[-1] == ("command", "cancel")
            assert not any(kind == "choice" for kind, _ in app.worker.jobs)

    asyncio.run(run())


def test_narrow_explorer_actions_are_reachable_by_keyboard():
    async def run():
        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("f3")
            app.worker.emit(
                "inspection",
                (
                    "profiles",
                    {
                        "profiles": [
                            {
                                "name": "Work",
                                "browser": "chrome",
                                "id": "chrome:fixture:Default",
                                "available": True,
                                "connection": "connected",
                            },
                        ]
                    },
                ),
            )
            await pilot.pause()
            app.query_one("#items", OptionList).focus()
            await pilot.press("down", "enter", "tab")
            await pilot.pause()
            assert app.focused.id == "primary"
            assert app.focused.region.bottom <= app.query_one("#explorer").region.bottom
            assert app.focused.region.y >= app.query_one("#explorer").region.y

    asyncio.run(run())


def test_draft_cannot_execute_behind_choice_and_stale_callback_is_harmless():
    async def run():
        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test() as pilot:
            await pilot.pause()
            composer = app.query_one(Composer)
            composer.load_text("open Work profile in Brave")
            await pilot.press("enter")
            composer.load_text("open editor")
            choice = Clarification("q", "Choose", (Choice("one", "Work"),), time.monotonic() + 120)
            app.worker.finish(AgentResult("Choose", clarification=choice, status="waiting"))
            await pilot.pause()
            await pilot.press("ctrl+s")
            assert app.worker.jobs == [("command", "open Work profile in Brave")]
            app.action_cancel_task()  # Same action used by the command palette.
            await pilot.pause()
            assert not isinstance(app.screen, ChoiceScreen)
            assert app.worker.jobs[-1] == ("command", "cancel")
            app._choose(("old-question", "old-choice"))
            assert len(app.worker.jobs) == 2

    asyncio.run(run())


def test_failed_explorer_read_and_closed_session_do_not_report_success():
    async def run():
        from raul.tui.explorer import Explorer

        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test() as pilot:
            await pilot.pause()
            app.job_kind = "inspect"
            app.worker.emit("error", "Guest discovery unavailable")
            app.worker.emit("idle", None)
            await pilot.pause()
            assert "refreshed" not in str(app.query_one("#task-state").render()).lower()
            app.worker.emit("fatal", "Session stopped")
            app.worker.emit("closed", None)
            await pilot.pause()
            assert app.status["archive"] != "Unlocked"
            assert not app.ready and not app.query_one(Explorer).enabled

    asyncio.run(run())


@pytest.mark.parametrize("line_count", [5, 15])
def test_resizing_keeps_latest_answer_visible_when_following_chat(line_count):
    async def run():
        from textual.containers import VerticalScroll

        app = RaulApp(worker_factory=FakeWorker)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            app._message("Raul", "\n".join(f"Answer line {i}" for i in range(line_count)))
            await pilot.pause()
            transcript = app.query_one("#transcript", VerticalScroll)
            last_answer = list(app.query(".message"))[-1]
            assert last_answer.body.region.bottom <= transcript.region.bottom
            await pilot.resize_terminal(80, 24)
            await pilot.pause()
            last_answer = list(app.query(".message"))[-1]
            assert last_answer.body.region.bottom <= transcript.region.bottom

    asyncio.run(run())
