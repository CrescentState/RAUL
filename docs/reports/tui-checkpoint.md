# Full-screen TUI and command reliability checkpoint

Implemented 2026-11-25. The approved design uses a full-screen Textual interface
with conversation plus explorer, a narrow-terminal view, and retained plain CLI.

## Delivered

- Persistent editable composer, multiline mode, paste, in-memory input history,
  scrollable conversation, streamed replies, command palette and keyboard help.
- Searchable profiles, browser windows/tabs, and capabilities. Selecting a row
  does not execute it; labelled actions use the existing validated command path.
- Single-use structured clarification IDs, no preselected default, blank-input
  protection, expiry, cancellation and stale-callback rejection.
- A single worker creates, uses and closes the runtime and SQLite archive. Tool
  jobs and discovery are serialized. Timers send UI notifications instead of
  printing over the full-screen interface. Passphrase dialogs are masked.
- Cooperative stop/quit preserves completed receipts and never promises rollback.
  UI drafts cannot submit behind a choice dialog or another modal.
- Plain mode shares the runtime and unlock policy. Interactive `raul chat` uses
  the TUI; `--plain` and non-TTY use the scrolling interface.

## Command fixes

Each original issue was first reproduced by a failing regression:

1. Empty Agent input can no longer select profile creation or extend a choice.
2. Create-profile-then-tab defers target resolution and binds to the returned
   stable profile ID after verified creation.
3. Browser sentence punctuation is accepted without changing quoted profile
   names, domain names or URL bytes.
4. Side-effect-free validation checks numeric bounds, known app restrictions and
   launch arguments before earlier effects. Runtime I/O failures remain possible
   and may leave completed steps; they are reported without automatic replay.

## Independent review and corrections

A fresh read-only reviewer found three important issues. All received failing
regressions and fixes before completion:

- A priority send shortcut could submit a hidden draft behind a choice dialog;
  stale selection callbacks could then crash. Submission is now blocked during
  choices/modal input, stale IDs are ignored, and cancellation retires the dialog.
- Punctuation normalization could strip a period/question mark from a URL ending
  in `brave.` or `chrome?`. URI token spans are now preserved exactly.
- Deferred profile operations postponed malformed URL validation until after
  creation. Shared launch argument validation now runs before any effects.

Two minor review findings were also corrected: closed sessions no longer show
unlocked/ready status, and failed discovery cannot claim the explorer refreshed.
Visual review added regressions for narrow action reachability and chat anchoring
on resize. Textual's built-in scroll anchoring is used rather than manual state.

## Verification

**321 Python tests passed**. **12 extension JavaScript tests passed**. Ruff lint
and formatting checks passed. Evidence includes:

- A wheel build passed; its contents include the TUI modules, stylesheet and
  shared runtime. The existing 50-case scripted tool evaluation passed 50/50;
  that is plumbing verification, not live model accuracy.
- Headless keyboard/UI tests: masked unlock, no default choice, structured single
  use, hidden-draft rejection, cancellation, streaming, palette/help, multiline
  input, resizing, short/long answer anchoring, and reachable narrow controls.
- Worker tests use a real disposable SQLite archive to verify thread ownership,
  duplicate submission rejection, password-wait cancellation and clean shutdown.
- Plain-mode selection and readable startup-error tests; real shared runtime
  note writes and encrypted archive persistence using disposable directories.
- Real disposable Brave and Chrome: named windows/tabs, unchanged window IDs for
  tab requests, aliases, create-profile-then-tab dependency, and Guest launches.
- Real desktop keyring: disposable credential store, archive restart without a
  passphrase prompt, forgotten-entry removal and missing-key lookup. Entry removed.
- A real PTY fixture session exercised startup, submission, help and safe quit;
  exported captures were visually inspected at 120x36 and 80x24.
- Dependency audit: 90 locked packages, zero reported known vulnerabilities or
  adverse statuses. This is advisory matching, not proof of security.

## Rulings and limits

Ruling: keep the existing workspace without commits or a worktree because all
project files were untracked at baseline. Cost: this change is not isolated from
other untracked project work. No files were staged, deleted or committed.

No screen-reader compatibility certification, live LLM answer-quality benchmark,
actual desktop reboot or physical brightness/volume checks were performed.
Stopping cannot roll back completed actions. Memory, voice, timer persistence,
multiline-note retrieval and the broader security-hardening batch remain separate.
Personal browser profiles and the already-running RAUL chat were not test targets.

## Explicit unmute follow-up

The owner-reported `unmute` and `unmute volume` phrases lacked deterministic
routing and were correctly refused as unresolved model-proposed effects. Added
explicit mute/unmute grammar and a nullable `muted` argument to the existing
`system.mute` tool: true sets 1, false sets 0, and omission retains explicit toggle
compatibility. The tool returns readable results only after the command succeeds.
Compound parsing now recognizes unmute without swallowing it as note content.
Five prompt regressions were first observed failing, then passing; parameterized
tool tests cover both states and toggle. Audio hardware was mocked, not changed.
Follow-up verification: 329 Python tests passed; Ruff lint and formatting passed.
