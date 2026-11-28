# RAUL codebase audit and fixes

> Browser feature update, 2026-11-21: the debug-port closer described below is now
> blocked and replaced with paired extension inventory and confirmed close plans.
> See [browser control setup and current behavior](../guides/browser-control.md). Earlier
> browser findings and verification results below describe the historical audit.


Date: 2026-11-21

What this repo does: RAUL is an M1 terminal assistant that uses a local model to
choose tools for notes, timers, desktop applications, audio volume, and brightness.
This audit assumes one owner and one CLI process on the documented Linux desktop.
Memory, voice, and audio capture remain future milestones.

## Confirmed findings — fixed

Each entry describes the original reproduction and the implemented fix. Source
locations refer to the corrected code. Regression coverage is in
`tests/unit/test_regressions.py`, with failed-turn coverage in
`tests/unit/core/test_agent.py`.

### Must fix

1. **Browser close used the wrong HTTP operation** (`raul/tools/system.py:175`).
   Selecting a discovered target sent `DELETE /json/<id>`, producing 404 responses
   on the documented DevTools interface. Closing now sends
   `GET /json/close/<id>`, with URL-quoted IDs. Tests enforce the method and route,
   rather than copying the old implementation. Without this fix, browser close
   remains broken despite the old green tests.

2. **Invalid browser selections closed everything** (`raul/tools/system.py:175`).
   An empty ID or a friendly name such as `brave` reached the close-all fallback.
   The argument is now required; empty values and undiscovered IDs fail without
   closing anything. Explicit `all` selects only page targets. The tool remains
   confirmation-gated. Results describe tabs rather than desktop windows and
   include the number closed before an HTTP failure. Tests cover omitted/empty
   arguments, unknown IDs, discovered IDs, mixed target types, empty or malformed
   discovery responses, connection failures, and partial closure. Without this
   fix, an invalid selection can close unrelated tabs in the controlled instance.

3. **Chrome requests could launch Brave** (`raul/tools/system.py:148`).
   With the repository's Brave default and no Chrome entry, requesting `chrome`
   fell back to `browser`. Browser aliases now search only matching desktop IDs
   already present in the allowlist; unavailable browsers fail clearly. Explicit
   configured application names retain precedence. Tests verify cross-browser
   rejection and allowlisted Chrome launch through `gio`. Without this fix, the
   assistant launches a different application from the one requested.

4. **Notes could follow a symlink outside their directory**
   (`raul/tools/notes.py:20`). A `notes.md` symlink to an outside file let safe-tier
   read and append operations access that file. Both operations now resolve through
   the existing `PathGuard`, rooted at the notes directory. Tests verify read and
   append rejection and unchanged outside-file content. Without this fix, note
   operations bypass their intended directory boundary.

### Should fix

5. **Browser profiles depended on the launch directory** (`raul/config.py:102`).
   Running with an absolute config path from another directory created the browser
   profile relative to that working directory. Profile paths now expand `~` and
   resolve relative to the configuration file, matching other config paths. Tests
   exercise both forms. Without this fix, different launches can use different
   profiles and browser state.

6. **Malformed model responses escaped normal error handling**
   (`raul/core/llm.py:50`, `raul/core/llm.py:77`). Invalid JSON, null message objects,
   and non-text content could raise uncaught exceptions; malformed stream JSON was
   silently discarded. Response parsing now raises `LLMError`, which the CLI
   already handles. Tests include malformed decision/stream payloads, server error
   objects, valid actions, normal streaming with usage events, and a disconnected
   stream. Without this fix, a bad server response can crash chat or appear to
   produce a successful empty answer.

7. **Failed model turns had no failure record or history boundary**
   (`raul/core/agent.py:78`). A model error after a successful tool left its result
   in history but no assistant message marking the interruption and no turn-failure
   audit event. The agent now preserves completed tool results, adds an interruption
   marker, records `turn_failed`, and re-raises the handled error. The regression
   verifies the successful tool audit entry remains and a later turn can answer.
   This preserves evidence of side effects; it does not guarantee that an LLM will
   never propose repeating an action.

8. **Timer cancellation and oversized durations were unreliable**
   (`raul/tools/timers.py:20`, `raul/tools/timers.py:30`). A callback that entered
   after cancellation still announced completion. Durations above the threading
   timeout limit could report success before the worker failed. Callbacks now
   announce only when they remove an active timer, and oversized durations are
   rejected before registration. Tests cover a cancelled callback, single firing,
   and overflow rejection. Cancellation cannot undo a callback that has already
   claimed the active timer.

9. **Configuration filesystem errors bypassed CLI diagnostics**
   (`raul/config.py:86`). A file occupying the configured data-directory path
   caused an uncaught filesystem exception. Config reads and directory creation
   now translate filesystem failures into `ConfigError`. A regression creates the
   file/directory conflict and checks that diagnostic. Tool invocation already
   wraps notes-write failures as `ToolError`; a directory at `notes.md` verifies
   that existing behavior without adding another error-handling layer.

## Verification

- Baseline: `.venv/bin/python -m pytest -q` — 57 passed.
- Final: `.venv/bin/python -m pytest -q` — 86 passed.
- `.venv/bin/ruff check .` — passed.
- Browser requests use `httpx.MockTransport`; no real tabs were closed.
- Filesystem reproductions use pytest temporary directories. No personal notes
  were read or modified by reproductions; the existing suite also loads repository
  config, whose loader ensures directory permissions.
- Inspected all implemented Python modules, existing unit tests, README,
  configuration, persona, existing reports, and relevant PRD/design requirements.
- Protocol reference: [official DevTools HTTP endpoints](https://chromedevtools.github.io/devtools-protocol/).
  Discovery lists inspectable targets; the close endpoint closes a target page.

## Remaining limitations and follow-up order

1. **Desktop verification:** launch Brave in an isolated session and verify startup,
   explicit tab close, and explicit `all`. Launch currently reports process creation,
   not verified browser readiness. Port 9222 is fixed; endpoint ownership is not
   authenticated, so another browser using that port can receive close requests.
   Multi-instance discovery/ownership requires a separate design and live checks.
   Chrome opens through its allowlisted desktop entry; this close tool controls
   only the endpoint used for RAUL's dedicated Brave instance.
2. **Local filesystem trust:** `PathGuard` rejects pre-existing symlink escapes,
   but resolving then opening is not atomic against another process replacing
   files concurrently. Descriptor-based file access is needed for a hostile shared
   filesystem. The current deployment assumes owner-controlled directories.
3. **Deferred features:** history trimming/summarization and timer persistence are
   not implemented. Long conversations can exceed the model context, and exiting
   the CLI loses timers. These remain documented milestone work, not completed fixes.

The historical live-suite runner and raw benchmark results referenced in older
reports are unavailable under `/tmp`; those results were not revalidated. Hardware
controls, real model quality, GPU performance, and real browser startup/closure
were not exercised during this audit. No dependencies were added and no commit
was created.

Verdict: the reproduced defects above are fixed with automated regression coverage;
real desktop behavior still needs an isolated live smoke test.
