"""Keyboard-first conversation with a responsive, read-only-first explorer."""

from functools import partial

from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import (
    Button,
    Collapsible,
    Footer,
    Input,
    RichLog,
    Static,
    TextArea,
)

from .explorer import Explorer
from .screens import ChoiceScreen, HelpScreen, PasswordScreen, safe_text
from .widgets import ChatMessage, Composer, Transcript
from .worker import SessionWorker


class SessionEvent(Message):
    def __init__(self, kind, value):
        super().__init__()
        self.kind, self.value = kind, value


class RaulApp(App):
    TITLE = "RAUL"
    SUB_TITLE = "Private, local assistant"
    BINDINGS = [
        Binding("f1", "help", "Help"),
        Binding("f2", "multiline", "Lines"),
        Binding("f3", "explorer", "Panels"),
        Binding("f5", "refresh", "Refresh"),
        Binding("ctrl+s", "send", "Send", show=False, priority=True),
        Binding("escape", "cancel_task", "Stop"),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]
    CSS_PATH = "app.tcss"

    def __init__(self, *, config_path=None, worker_factory=SessionWorker):
        super().__init__()
        self.config_path, self.worker_factory = config_path, worker_factory
        self.worker = None
        self.busy, self.ready, self.closing = True, False, False
        self.status = {"model": "Connecting", "archive": "Locked", "browser": "Starting"}
        self.active_reply = None
        self.streamed = ""
        self.input_history = []
        self.history_index = 0
        self.draft = ""
        self.explorer_override = None
        self.choice = None
        self.job_kind = None
        self.inspection_ok = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static("RAUL\nPRIVATE · LOCAL", id="brand", markup=False)
            yield Static("Connecting to your local session…", id="services", markup=False)
            yield Button("Retry", id="retry")
        with Horizontal(id="workspace"):
            with Vertical(id="conversation"):
                yield Transcript(id="transcript")
                with Collapsible(title="Activity · details", collapsed=True, id="activity"):
                    yield RichLog(id="activity-log", min_width=0, wrap=True, max_lines=200)
            yield Explorer(id="explorer")
        with Vertical(id="compose-area"):
            yield Static("Starting…", id="task-state", markup=False)
            with Horizontal(id="compose-row"):
                yield Composer(
                    id="composer",
                    placeholder="Ask RAUL or type / for commands…",
                    show_line_numbers=False,
                    highlight_cursor_line=False,
                )
                yield Button("Send", id="send", variant="primary", disabled=True)
            yield Static(
                "Enter sends · F2 multiline · Ctrl+P commands · Up/Down history",
                id="input-help",
                markup=False,
            )
        yield Footer(show_command_palette=False)

    def on_mount(self):
        self.theme = "textual-dark"
        self.query_one("#retry").display = False
        self._enable_controls()
        self._resize_explorer()
        self._message(
            "Raul",
            "Ready for your next task. Clear requests run directly; "
            "ambiguous targets get a choice. F1 shows keyboard help.",
        )
        self.query_one(Composer).focus()
        self._start_worker()
        self.set_interval(1, self._expire_choice)

    def _start_worker(self):
        self.worker = self.worker_factory(
            lambda kind, value: self.post_message(SessionEvent(kind, value)),
            config_path=self.config_path,
        )
        self.worker.start()

    def _message(self, role, text="", state=""):
        card = ChatMessage(role, text, state)
        transcript = self.query_one(Transcript)
        transcript.mount(card)
        if role == "You":
            transcript.scroll_end(animate=False)
        return card

    def _state(self, text):
        self.query_one("#task-state", Static).update(Text(safe_text(text)))

    def _service_status(self):
        self.query_one("#services", Static).update(
            Text("   ".join(f"{name.title()}: {value}" for name, value in self.status.items()))
        )

    @on(SessionEvent)
    def receive(self, event):
        kind, value = event.kind, event.value
        if kind == "status":
            self.status.update(value)
            self._service_status()
        elif kind == "password":
            prompt, response = value
            self.push_screen(PasswordScreen(prompt), lambda secret: response.put(secret))
        elif kind == "ready":
            self.ready, self.busy = True, False
            self._state("Ready · Ask a question or choose a command")
            self._enable_controls()
        elif kind == "text":
            if self.active_reply:
                self.streamed += value
                self.active_reply.update_text(self.streamed, "Responding")
        elif kind == "activity":
            state, detail = value
            self._state(("Running · " if state == "tool" else "Working · ") + safe_text(detail))
        elif kind == "tool":
            status = (
                "Choice needed"
                if getattr(value, "needs_choice", False)
                else ("Completed" if value.ok else "Failed" if value.approved else "Blocked")
            )
            self.query_one("#activity-log", RichLog).write(
                Text(f"{value.name} · {status}\n{safe_text(value.result)}")
            )
        elif kind == "result":
            self.choice = value.clarification
            if self.active_reply:
                self.active_reply.update_text(
                    value.text,
                    {
                        "waiting": "Choice needed",
                        "failed": "Failed",
                        "cancelled": "Stopped",
                    }.get(value.status, ""),
                )
            elif value.text:
                self._message("Raul", value.text)
            self.active_reply = None
            self.streamed = ""
            if self.choice and not self.closing:
                self.push_screen(ChoiceScreen(self.choice), self._choose)
            self._state(
                "Choose an option to continue"
                if self.choice
                else {
                    "failed": "Task stopped · See the result above",
                    "cancelled": "Stopped · Completed actions were retained",
                }.get(value.status, "Ready")
            )
        elif kind == "inspection":
            self.inspection_ok = True
            view, data = value
            self.query_one(Explorer).accept(view, data)
        elif kind in {"notice", "timer"}:
            self._message("Timer" if kind == "timer" else "System", safe_text(value))
            if kind == "timer":
                self.notify(safe_text(value), title="Timer finished", timeout=10)
        elif kind in {"error", "fatal"}:
            self.inspection_ok = False
            if self.active_reply:
                self.active_reply.update_text(str(value), "Stopped")
                self.active_reply = None
            else:
                self._message("System", safe_text(value), "Stopped")
            self._state(
                "Session unavailable · Retry startup or quit"
                if kind == "fatal"
                else "Task failed · No automatic retry"
            )
            if kind == "fatal":
                self.ready = False
        elif kind == "idle":
            self.busy = False
            self._enable_controls()
            if self.job_kind == "inspect" and self.inspection_ok:
                self._state("Ready · Explorer refreshed")
        elif kind == "closed":
            self.ready, self.busy = False, False
            self.status.update(model="Disconnected", archive="Locked", browser="Stopped")
            self._service_status()
            if self.closing:
                self.exit()
            else:
                self.query_one("#retry").display = True
                self._enable_controls()

    def _submit(self, kind, value, label=None):
        if (
            self.choice
            or self.closing
            or not self.worker
            or any(isinstance(s, PasswordScreen) for s in self.screen_stack)
            or not self.worker.submit(kind, value)
        ):
            return False
        self.busy, self.job_kind = True, kind
        self.inspection_ok = False
        self._enable_controls()
        self._state(
            "Reading explorer…" if kind == "inspect" else "Working… · Esc stops remaining steps"
        )
        if kind != "inspect":
            self._message("You", label or str(value))
            self.active_reply = self._message("Raul", "", "Working")
            self.streamed = ""
            self.query_one(Composer).focus()
        return True

    @on(Composer.Send)
    @on(Button.Pressed, "#send")
    def action_send(self):
        if self.screen is not self.screen_stack[0] or self.choice:
            return
        composer = self.query_one(Composer)
        text = composer.text
        if not text.strip() or self.busy or not self.ready:
            return
        if text.strip() in {"/quit", "/exit"}:
            self.action_quit()
            return
        if text.strip() == "/help":
            composer.load_text("")
            self.action_help()
            return
        if self._submit("command", text):
            self.input_history.append(text)
            self.history_index = len(self.input_history)
            self.draft = ""
            composer.load_text("")

    def _choose(self, selection):
        current = self.choice
        if current is None:
            return
        if selection and (
            selection[0] != current.id or not any(c.id == selection[1] for c in current.choices)
        ):
            return
        self.choice = None
        if self.closing:
            return
        if selection:
            label = next(c.label for c in current.choices if c.id == selection[1])
            self._submit("choice", selection, "Choose: " + label)
        else:
            self._submit("command", "cancel")

    def _expire_choice(self):
        import time

        if self.choice and time.monotonic() >= self.choice.expires_at:
            if isinstance(self.screen, ChoiceScreen):
                self.screen.dismiss(None)
            self._state("Choice expired · Repeat the request")

    @on(Composer.Recall)
    def recall_input(self, event):
        if self.busy or not self.input_history:
            return
        composer = self.query_one(Composer)
        if self.history_index == len(self.input_history):
            self.draft = composer.text
        self.history_index = max(
            0, min(len(self.input_history), self.history_index + event.direction)
        )
        composer.load_text(
            self.draft
            if self.history_index == len(self.input_history)
            else self.input_history[self.history_index]
        )
        composer.move_cursor(composer.document.end)

    def action_multiline(self):
        composer = self.query_one(Composer)
        composer.multiline = not composer.multiline
        composer.set_class(composer.multiline, "multiline")
        self.query_one("#input-help", Static).update(
            "Multiline · Enter adds a line · Ctrl+S sends · F2 normal mode"
            if composer.multiline
            else "Enter sends · F2 multiline · Ctrl+P commands · Up/Down history"
        )
        composer.focus()

    def action_help(self):
        self.push_screen(HelpScreen())

    def action_cancel_task(self):
        if self.choice:
            screen = next((s for s in self.screen_stack if isinstance(s, ChoiceScreen)), None)
            if screen:
                while self.screen is not screen:
                    self.pop_screen()
                screen.dismiss(None)
            else:
                self._choose(None)
        elif self.busy and self.worker:
            self.worker.request_stop()
            self._state("Stopping after the current step… Completed actions cannot be undone.")
        else:
            self._state("No active task to cancel")

    def action_quit(self):
        self.closing = True
        self._state("Closing safely after the current step…")
        self._enable_controls()
        if self.worker and self.worker.thread.is_alive():
            self.worker.close()
        else:
            self.exit()

    @on(Button.Pressed, "#retry")
    def retry_startup(self):
        if self.worker and self.worker.thread.is_alive():
            return
        self.query_one("#retry").display = False
        self.busy, self.ready = True, False
        self.status = {"model": "Connecting", "archive": "Unlocking", "browser": "Starting"}
        self._service_status()
        self._state("Reconnecting…")
        self._start_worker()

    def on_resize(self, event: events.Resize):
        self._resize_explorer(event.size.width)

    def _resize_explorer(self, width=None):
        if self.is_mounted:
            narrow = (self.size.width if width is None else width) < 110
            shown = not narrow if self.explorer_override is None else self.explorer_override
            self.set_class(narrow, "narrow")
            self.query_one("#explorer").display = shown
            self.query_one("#conversation").display = not (shown and narrow)

    def action_explorer(self):
        current = self.query_one("#explorer").display
        self.explorer_override = not current
        self._resize_explorer()
        if not current:
            self.query_one("#filter", Input).focus()
            self.action_refresh()
        else:
            self.query_one(Composer).focus()

    @on(Explorer.Inspect)
    def inspect_view(self, event):
        self._submit("inspect", event.view)

    @on(Explorer.Command)
    def explorer_command(self, event):
        self._submit("command", event.text, event.label)

    @on(Explorer.Insert)
    def insert_example(self, event):
        self.query_one(Composer).load_text(event.text)
        self.query_one(Composer).focus()

    def action_refresh(self):
        self.query_one(Explorer).request_refresh()

    def _enable_controls(self):
        if not self.is_mounted:
            return
        available = self.ready and not self.busy and not self.closing
        self.query_one("#send", Button).disabled = (
            not available or not self.query_one(Composer).text.strip()
        )
        self.query_one(Explorer).enable(available)

    @on(TextArea.Changed, "#composer")
    def edited(self):
        self._enable_controls()

    def get_system_commands(self, screen):
        yield from super().get_system_commands(screen)
        yield SystemCommand("Help", "Keyboard guide and examples", self.action_help)
        yield SystemCommand(
            "Toggle explorer", "Profiles, browser tabs and tools", self.action_explorer
        )
        yield SystemCommand("Refresh explorer", "Read current information", self.action_refresh)
        for view in ("profiles", "browsers", "tools"):
            yield SystemCommand(
                "Show " + view, "Open the " + view + " explorer", partial(self.show_view, view)
            )
        yield SystemCommand("Stop task", "Stop remaining steps safely", self.action_cancel_task)

    def on_unmount(self):
        if self.worker:
            self.worker.close()

    def show_view(self, view):
        self.explorer_override = True
        self._resize_explorer()
        self.query_one(Explorer).open_view(view)
