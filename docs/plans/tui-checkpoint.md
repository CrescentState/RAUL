# Full-screen TUI and command reliability checkpoint

Approved design: conversation plus explorer on wide terminals, collapsed explorer
on narrow terminals, plain CLI fallback, and four command-handling fixes.

- [x] Reproduce and fix empty replies, dependent profile creation, punctuation,
      and preflight validation.
- [x] Add structured choices, progress, and cooperative cancellation.
- [x] Share runtime ownership between plain CLI and the single-worker TUI.
- [x] Build Textual chat, explorer, composer, masked unlock and keyboard flows.
- [x] Verify headless UI, terminal rendering, regressions and browser smoke tests.
- [x] Review the completed change and record evidence and remaining limitations.

Ruling: preserve the existing workspace without commits/worktrees — all project
files were untracked at task start; staging them would include unrelated work.

No archive encryption, browser extension protocol, memory or voice expansion is
part of this checkpoint. Textual is the sole new runtime dependency.

Progress: the four regressions were observed failing, then passing. Structured
choices are single-use; cooperative cancellation retains completed receipts.
The shared runtime and single-worker archive ownership tests pass. Headless UI
checks cover masked unlock, explicit choices, resizing, and reachable explorer
actions. Visual review prompted narrower footer labels and resize scroll fixes.

Final: fixed hidden modal submissions and obsolete choice callbacks — regression
observed RED, then GREEN; full suite 321 passed.
Final: fixed URL suffix punctuation rewriting — both URL regressions RED→GREEN.
Final: fixed deferred URL preflight — no profile creation before malformed URL
rejection, RED→GREEN.
Final: fixed stale closed-session status and misleading failed-refresh status —
regression RED→GREEN. No deferred review findings.
Final: built-in scroll anchoring verified for short and long answers after resize;
all 11 headless UI interaction cases pass.
Final: Python 321 passed; JavaScript 12 passed; Ruff lint/format pass; wheel includes
CSS and modules; 90 locked dependencies audited with no known advisories. Real
Brave/Chrome and temporary keyring checks passed. PTY fixture and captured wide /
narrow layouts inspected. Screen-reader and live LLM answer-quality checks were
not performed. Existing untracked project work was preserved without a commit.
