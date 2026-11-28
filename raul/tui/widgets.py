"""Conversation messages and an editable, keyboard-aware composer."""

from rich.text import Text
from textual.containers import Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Label, Static, TextArea

from .screens import safe_text


class Transcript(VerticalScroll):
    def on_mount(self):
        self.anchor()


class ChatMessage(Vertical):
    def __init__(self, role, text="", state=""):
        super().__init__(classes="message " + role.casefold())
        self.role, self.text, self.state = role, text, state
        self.speaker = Label(role + (" · " + state if state else ""), classes="speaker")
        self.body = Static(Text(safe_text(text)), classes="message-body")

    def compose(self):
        yield self.speaker
        yield self.body

    def update_text(self, text, state=""):
        self.text = text
        self.body.update(Text(safe_text(text)))
        self.speaker.update(self.role + (" · " + state if state else ""))


class Composer(TextArea):
    multiline = False

    class Send(Message):
        pass

    class Recall(Message):
        def __init__(self, direction):
            super().__init__()
            self.direction = direction

    async def _on_key(self, event):
        if event.key == "enter" and not self.multiline:
            event.prevent_default()
            event.stop()
            self.post_message(self.Send())
            return
        if event.key in {"up", "down"} and not self.multiline:
            event.prevent_default()
            event.stop()
            self.post_message(self.Recall(-1 if event.key == "up" else 1))
            return
        await super()._on_key(event)
