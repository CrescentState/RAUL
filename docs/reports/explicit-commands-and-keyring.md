# Explicit commands and keyring checkpoint

Implemented on 2026-11-24. Exact owner requests now authorize their requested
arguments without a second approval prompt. Model-proposed effects that cannot
be resolved from owner text are denied and returned for clarification. This is
bounded command interpretation, not unrestricted natural-language autonomy.

## Behavior

- Actual profile names, saved aliases, unique word-boundary prefixes, Guest mode,
  and URLs remain intact. Duplicate/conflicting names produce actual choices.
- Missing profiles offer creation or available profiles; an explicit create
  command runs directly. Existing-name creation conflicts stop before creation.
- Supported compound requests run in order. Discoverable ambiguity is resolved
  before effects; dependent discovery occurs after the preceding launch.
- A numbered/name reply resumes the original request. Changed profile metadata,
  changed/moved/missing tabs, expired choices, and uncertain outcomes prevent
  silent substitution or automatic retry. New tabs after a window choice survive.
- Explicit all-browser closure retains its global scope. Profile filters bind to
  stable IDs. Multiple tab keys can be selected explicitly.
- The archive key is stored only in desktop Secret Service and process memory,
  never a project file, command argument, audit record, or model context. Stored
  keys are validated against the current archive. Manual unlock remains available
  if the desktop vault is locked, unavailable, missing the entry, or invalid.
- `raul history forget-key` removes the current credential without decrypting the
  archive. A later successful passphrase unlock remembers the key again.

## Verification

- Full Python regression suite: **276 passed**. Ruff lint and format checks passed.
- Existing 50 tool-use prompt examples remain resolvable; this compatibility test
  measures deterministic action/argument interpretation, not live model accuracy.
- Extension JavaScript suite: 12 tests passed.
- Real desktop keyring: temporary credential store, close/reopen of a disposable
  archive without a password prompt, forgotten-entry removal, and missing-key
  lookup passed. The test entry was deleted afterward.
- Real disposable Brave and Chrome: explicit named launch, alias resolution,
  explicit new-profile creation with name verification, and Guest launch passed
  through the Agent command path without invoking approval or the model.
- Real isolated Brave extension: discovery, exact closure, stale/moved refusal,
  latest-window closure, new-tab survival, and close-all passed.

The first revised Guest smoke opened the default Guest landing screen, whose
accessibility controls were not ready for address inspection. The smoke now
requests the supported explicit `about:blank` page; both browsers passed. No
closure or creation was retried after an uncertain execution.

## Rollout and limits

Restart any already-running RAUL chat to load the Python changes. Enter the
existing archive passphrase once; subsequent launches use the unlocked desktop
keyring. Existing archives are retained. No personal browser profiles were used
for smoke tests, and no system browser policy rollout was performed.

A desktop reboot or an actual locked-vault session was not exercised. Keyring
fallback is covered with isolated tests; the real smoke verified the currently
unlocked desktop vault. Desktop-account access also grants access to remembered
keys. Keep the archive passphrase for recovery. Voice authentication and arbitrary
website interactions remain outside this checkpoint. The live LLM benchmark was
not rerun.

## Readable-output follow-up

The chat response paths and `/profiles` and `/browsers` now share a formatter for
browser results. Profile names and connection status are readable by default;
window/tab listings retain titles, URLs and actionable IDs. Empty/partial
inventories retain their coverage limits and warnings. Failed closure receipts
report confirmed closures and uncertainty without presenting internal JSON as
the conversational answer. Tool events, tool history and archive data retain
original structured payloads. Explicit requests for JSON remain supported on the
model-routed response path. No language-model call is needed to format the result.

## Named-tab parsing correction

A reported request, `open a tab in mgmits.ac.in profile in chrome`, exposed a
parser bug: the broad profile-launch pattern consumed `a tab in` as part of the
profile name. Its missing-profile flow then offered creation of that malformed
name. The available `mgits.ac.in` name also differed from the requested spelling.

The parser now recognizes tab/window intent before the broad profile form.
`browser.prepare_open` accepts a backward-compatible `new_tab` boolean, retained
by the single-use plan and launch receipt. Tab launches supply the requested URL
or `about:blank` without forcing `--new-window`. Responses report the actual
requested kind. Missing tab targets offer existing-profile selection only, and
the launch service rejects creation even if such a plan is invoked directly.

Verification: **295 Python tests passed**, including the reported typo/numbered
selection, explicit tab/window grammar, optional URL, and creation prevention.
Real disposable Chrome and Brave checks confirmed exactly one additional tab and
unchanged window IDs. The smoke now waits for the preceding window launch to
settle before measuring tab/window counts. Explicit profile creation and Guest
launch also passed. No personal or previously accidental profile was deleted.
