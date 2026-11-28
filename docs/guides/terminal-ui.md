# RAUL terminal interface

Install the locked dependencies and start the local model as described in the
README, then run:

```sh
uv sync
uv run raul chat
```

Interactive terminals open the full-screen UI. For the scrolling interface, use:

```sh
uv run raul chat --plain
```

Non-TTY input/output automatically uses the plain interface. Exit an older RAUL
chat before opening a new one: both use the same local browser bridge port. The
implementation does not stop your existing chat automatically.

## Layout and navigation

The header shows the session's model, archive and browser-bridge state. Bridge
ready means RAUL is listening, not that every browser profile is connected.
The conversation streams readable answers, with tool receipts under expandable
Activity details. The explorer contains searchable Profiles, Browsers and Tools.

At 110 columns or wider, the explorer sits beside the conversation. At narrower
sizes it is a separate, scrollable view toggled by F3. Tab moves between controls;
focused actions scroll into view. Profile names are the actual browser names.
"Not connected" never means "closed". Discovery warnings remain visible.

| Key | Action |
| --- | --- |
| Enter | Send in normal mode; select a highlighted list item |
| F2 | Toggle multiline editing |
| Ctrl+S | Send multiline text |
| Up / Down | Recall input history in normal composer mode; navigate lists |
| Tab / Shift+Tab | Move keyboard focus |
| Ctrl+P | Open the command palette |
| F1 | Keyboard help |
| F3 | Show/hide the explorer |
| F5 | Refresh the explorer while idle |
| Esc | Cancel a choice or request stopping after the current step |
| Ctrl+Q | Close safely after the current step |

Pasting text never submits it automatically. Input history stays in memory; it is
not written to a new plaintext history file. User requests continue to use the
existing encrypted conversation archive.

## Choices and actions

Clear commands execute directly. Ambiguous targets produce a choice dialog with
no selected default: use arrows, then Enter. Blank submissions cannot authorize
creation or another effect. Esc cancels the task. Choices expire after two
minutes and are single-use. A draft cannot be submitted behind a choice dialog.

Selecting an explorer row only selects it. Profile actions explicitly request a
window, a tab, or a profile-specific listing. Closing requires activating the
labelled Close action; all-browser closure is explicitly labelled. Tools can
insert example commands into the composer without executing them. Browser IDs
are resolved and revalidated through the same agent pipeline as typed commands.
Browser discovery is serialized with tasks. Guest inspection occurs on requested
browser refreshes, not a background timer; its accessibility helper may briefly
select tabs while inspecting addresses and attempt to restore the previous state.

Only one task runs at a time. You may draft text while it is busy, but submission
and effectful explorer actions are disabled. Stopping is cooperative: a currently
running tool can finish, and its receipt is retained. Stopping cannot undo completed
actions, and uncertain actions are never automatically retried.

## Startup and errors

The unlocked desktop keyring normally opens the archive automatically. If a
passphrase is required, a masked input dialog appears. Its contents are not added
to the transcript, tool details, command history or audit log. Esc cancels unlock.

If startup fails, the error and Retry control remain visible. Retry starts a new
session; it does not replay an interrupted task. A runtime failure reports partial
results honestly. Closed sessions no longer display stale unlocked/ready statuses.
Timer notifications appear as separate messages without overwriting the composer.

Existing slash commands remain available: `/profiles`, `/browsers`, `/tools`,
`/reset`, `/quit`, and `/exit`; `/help` opens keyboard help. `/reset` clears the
agent's active context, while the visible transcript and encrypted archive remain.

## Verified layout captures

These use fixture data and are not screenshots of personal browser information:

- [Wide conversation and explorer](../reports/assets/tui-wide.svg)
- [Narrow conversation](../reports/assets/tui-narrow.svg)
- [Narrow explorer](../reports/assets/tui-explorer.svg)

To explore a safe fixture interface without any personal archive or real tools:

```sh
.venv/bin/python tests/eval/tui_smoke.py --interactive
```

Keyboard, resizing and terminal captures have been checked. Screen-reader
compatibility has not been verified with a named terminal/assistive-technology
combination. Use `--plain` where a full-screen terminal is unsuitable.

## Audio commands

`Unmute`, `Unmute volume`, and `Unmute audio` explicitly unmute the default
output. `Mute` and `Mute volume` explicitly mute it. Repeating either command
keeps the requested state; only `Toggle mute` flips the state. These commands
also work as steps in compound requests and need no model inference or extra
approval. Unmuting does not implicitly change the volume level or microphone.
