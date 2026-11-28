"""Small keyboard-accessible dialogs; credentials never enter chat history."""

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option


def safe_text(value):
    return "".join(c for c in str(value) if c.isprintable() or c in "\n\t")


class PasswordScreen(ModalScreen):
    BINDINGS = [("escape", "cancel", "Cancel"), ("ctrl+q", "quit_app", "Quit")]
    DEFAULT_CSS = """
    PasswordScreen { align: center middle; }
    PasswordScreen > Vertical { width: 64; max-width: 95%; height: auto;
        border: solid $accent; padding: 1 2; background: $surface; }
    PasswordScreen Input { margin: 1 0; }
    """

    def __init__(self, prompt):
        super().__init__()
        self.prompt = prompt

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(Text(safe_text(self.prompt)))
            yield Input(password=True, id="password", placeholder="Passphrase (hidden)")
            yield Static("Used only to unlock your archive. Esc cancels.", markup=False)
            yield Button("Unlock", id="unlock", variant="primary")

    def on_mount(self):
        self.query_one(Input).focus()

    @on(Input.Submitted)
    @on(Button.Pressed, "#unlock")
    def unlock(self):
        field = self.query_one(Input)
        if field.value:
            secret = field.value
            field.value = ""
            self.dismiss(secret)

    def action_cancel(self):
        self.query_one(Input).value = ""
        self.dismiss(None)

    def action_quit_app(self):
        self.action_cancel()
        self.app.action_quit()


class ChoiceScreen(ModalScreen):
    BINDINGS = [("escape", "cancel", "Cancel task")]
    DEFAULT_CSS = """
    ChoiceScreen { align: center middle; }
    ChoiceScreen > Vertical { width: 82; max-width: 95%; height: auto;
        max-height: 90%; border: solid $warning; padding: 1 2; background: $surface; }
    ChoiceScreen OptionList { height: auto; min-height: 3; max-height: 12; margin: 1 0; }
    """

    def __init__(self, clarification):
        super().__init__()
        self.clarification = clarification

    def compose(self):
        with Vertical():
            yield Label("Choose a target")
            yield Static(Text(safe_text(self.clarification.prompt)))
            yield OptionList(
                *(Option(Text(safe_text(c.label)), id=c.id) for c in self.clarification.choices),
                id="choices",
                markup=False,
            )
            yield Static(
                "Use arrows to select, Enter to choose. Esc cancels the task.", markup=False
            )
            yield Button("Cancel task", id="cancel-choice")

    def on_mount(self):
        choices = self.query_one(OptionList)
        choices.highlighted = None
        choices.focus()

    @on(OptionList.OptionSelected)
    def selected(self, event):
        self.dismiss((self.clarification.id, event.option.id))

    @on(Button.Pressed, "#cancel-choice")
    def action_cancel(self):
        self.dismiss(None)


class HelpScreen(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close"), ("f1", "dismiss", "Close")]
    DEFAULT_CSS = """
    HelpScreen { align: center middle; }
    HelpScreen > Vertical { width: 78; max-width: 95%; height: auto;
        border: solid $accent; padding: 1 2; background: $surface; }
    """

    def compose(self):
        with Vertical():
            yield Label("RAUL — keyboard guide")
            yield Static(
                "Enter       Send message (normal mode)\n"
                "F2          Toggle multiline: Enter adds a line; Ctrl+S sends\n"
                "Ctrl+P      Commands and navigation\n"
                "F3          Show or hide explorer\n"
                "Tab         Move focus; arrows navigate lists\n"
                "Esc         Cancel a choice, or stop after the current step\n"
                "Ctrl+Q      Close safely after the current step\n\n"
                "/profiles   Available browser profiles\n"
                "/browsers   Visible windows and tabs\n"
                "/tools      Supported tools\n"
                "/reset      Clear conversation; retain encrypted archive\n\n"
                "Clear commands run directly. Choices need an explicit selection.\n"
                "Stopping cannot undo actions that already completed.\n"
                "Command history stays in memory. Raw tool details are expandable.",
                markup=False,
            )
            yield Button("Back to conversation", id="help-close")

    @on(Button.Pressed)
    def close_help(self):
        self.dismiss()
