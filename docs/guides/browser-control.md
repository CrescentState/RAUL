# Browser windows and tabs

RAUL uses a local extension to identify tabs by title, URL, browser, profile, and
window. It can close individual tabs, selected groups, all tabs in one window,
the latest observed window, or everything in connected profiles. This includes
windows opened manually, not just those opened through chat.

## One-time automatic setup (this OS user)

Run from the RAUL project directory:

```sh
.venv/bin/python -m raul.browser.setup prepare
sudo -v
.venv/bin/python -m raul.browser.setup install --bundle data/browser-install
```

Preparation creates a persistent signing key and signed extension, an update
manifest, native-host registrations, and a user-service definition. Installation
registers the connector once for Chrome and Brave, adds RAUL-owned machine policies,
and starts a local package server at `127.0.0.1:8766`. Chrome and Brave display a
managed-browser notice. The policies apply machine-wide, but native-host access
and RAUL credentials are restricted to this OS user; other users do not gain access
to this user's RAUL instance. Existing extension-policy conflicts abort installation.

Restart browsers when convenient, or reload browser policies; do not close unsaved
work for setup. Existing and newly created ordinary profiles receive the extension
automatically when the browser loads policies and the local update service is
available. Start `uv run raul chat`, then use `/browsers`. No token entry, browser
selection, or manual extension loading is needed per profile. Names come from the browser’s saved profile names, such as Personal or Professional.
The native connector matches the extension’s own stored profile marker to the
corresponding browser profile metadata; it never guesses from the last-used profile.
Internal IDs still distinguish sessions, but are not used as display names.
Rename profiles through browser settings; names refresh on reconnection, normally
within about 90 seconds. The extension options page shows the detected name.
If the profile cannot be matched uniquely or storage is unreadable/compressed,
it displays “Unnamed profile” rather than assigning the wrong name.

The extension uses a native-messaging handshake bound to its signing identity.
The connector identifies the parent browser and supplies the local credential.
The old manually loaded extension at the repository path is blocked by RAUL's
migration policy to avoid duplicate inventories. Old development installs retain
credential compatibility, but the options page no longer asks for a token.

The signing key and credential live under `data` with owner-only permissions.
Retain the signing key across releases: changing it changes the extension identity.
To deploy updated code, bump the extension version and rerun prepare; the package
server serves the new signed version without per-profile setup. The legacy
`browser_profile_dir` setting remains accepted but no longer controls launches.
For a custom config data directory, pass `--data` to preparation to match it.

Uninstall only RAUL-owned deployment files:

```sh
sudo -v
.venv/bin/python -m raul.browser.setup uninstall --bundle data/browser-install
```

Changed files are preserved or cause a refusal instead of overwriting/removing
unrelated policies. Signing material and application data are retained. Browser
extensions may remain installed after policy removal and can then be removed
normally. The local service is disabled by uninstall.

### Guest windows and private exclusion

Guest windows use Linux accessibility (AT-SPI) because browser extensions are not
available in Guest mode. Installed system-Python GI/AT-SPI bindings are required.
RAUL recognizes Guest from exact browser-toolbar controls, never page text or a
page title. It excludes incognito/private windows, and the extension also declares
`incognito: not_allowed` and filters incognito results defensively.

Guest inspection may select tabs to read their displayed address, restoring the
previous selected tab and attempting to restore window focus. It reads browser
controls, not page bodies. Guest pinned status is reported as unknown. Guest opening
order is unknown, so choose exact window IDs instead of `latest` when Guest windows
are included. Controls must be accessible and recognizable in English; unsupported
or changed UI fails closed. Window/tab identities include the browser process
start time and accessible object path, preventing reuse after restart. Confirmed
closures recheck selected targets before acting on their exact close controls.

Current installation status: implementation and signed artifacts are prepared.
Activation on the development machine was stopped by `sudo` requiring interactive
authentication; no system policies, native registrations, or services were installed.
The commands above complete that one-time activation.

## Chat examples

- “Show my browser windows and tabs.” (`/browsers` bypasses model interpretation.)
- “Close the YouTube tab in Brave.”
- “Close all YouTube tabs.”
- “Close the window containing Gmail.”
- “Close Brave.” — selects the latest Brave window observed by the extension.
- “Close all Brave windows.”
- “Close all browsers.” — includes connected ordinary profiles and verified Guest windows.
- “Close these tabs: [paste tab keys from the inventory].”

Tab keys and window IDs are shown in the inventory. If multiple tabs/windows
match a singular request, RAUL refuses the ambiguous selection; choose IDs or say
explicitly that you want all matches. Browser/profile filters are exact names;
title/URL queries are case-insensitive substrings, not inferred page activity.

Clear owner commands execute directly after preparing and validating the exact
selection. Ambiguous selections show numbered choices with current names, IDs,
and tab titles/URLs; selecting one resumes the original task without approval. Tab titles/URLs are untrusted page data, never
instructions to RAUL.

## How selection and execution work

- `browser.list(browser?, profile?)`: obtains live inventories from connected
  profiles. IDs include a connection session so different profiles cannot collide.
- `browser.prepare_close(kind, browser?, profile?, query?, window_id?, tab_ids?,
  all_matches?, latest?)`: returns an exact preview and a plan ID, valid for 120
  seconds. `kind` is `tabs` or `windows`. Window selections include that window's
  current tabs. Bulk selection must be explicit.
- `browser.close(plan_id)`: executes the requested selection and consumes the plan once. The extension
  validates the selected tabs' window, title, URL, and pinned status before any
  removals in that profile, then rechecks each tab immediately before removal.
  A stale selection must be prepared again.

New tabs opened after preview are never added to the selection. Consequently, a
window that gains a new tab between preparation and execution stays open with that new tab.
Moving a selected tab to another window invalidates the preview. The browser API
cannot make checking and removing a tab atomic; rechecking narrows that race.

Closure results report exact successes and failures. A timeout has an unknown
outcome and is not retried automatically; refresh the inventory before another
request. Across multiple profiles an earlier group can close before a later
profile fails. Connection failure never proves that all browser windows are closed.
The old `system.browser.close` debug-port tool is blocked.

Window creation order is recorded while the extension is active. Existing windows
seen for the first time have unknown creation order; the extension does not guess
that the focused window is the newest. Browser restart or extension reload can
reset this ordering, requiring an exact window selection.

## Local data and verification

The command bridge binds only to loopback, requires a bearer token, and accepts bounded
JSON messages. There is no cloud service. The extension reads tab metadata; it
does not inspect page bodies, screenshots, passwords, or cookies. Titles, URLs,
and previews enter RAUL's existing local conversation and audit logs.

Automated checks:

```sh
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/ruff format --check raul tests
node --experimental-default-type=module tests/extension/control.test.mjs
```

Tests cover namespaced IDs, filtering, ambiguity, latest-window selection, bulk
selection, expiring/single-use previews, denial, HTTP authentication, real loopback
command exchange with a simulated extension, stale/moved tabs, new-tab exclusion,
and partial/uncertain failures. The JavaScript tests mock the browser API. An opt-in real-browser check is also
available:

```sh
.venv/bin/python tests/eval/browser_smoke.py
```

It launches an isolated, disposable headless Brave profile, loads and pairs the
extension, verifies named-tab closing and sibling preservation, refuses a moved-tab
preview, closes the latest window, preserves tabs created after preview, and closes
all test windows. It requires the bridge port to be free and does not touch normal
profiles. This real Brave check passed on 2026-11-21. Visible desktop behavior and
Chrome-specific extension setup still require verification after pairing your
normal profiles.

For the live check, use disposable tabs: create two windows, drag one tab into a
third, inspect `/browsers`, close a named tab, close the latest window, and finally
close all connected windows. Include a window opened manually. During a preview,
move a selected tab and verify closure refuses; open an unselected new tab and
verify it survives. Never test bulk closure on unsaved work.

API references: [Windows and tab enumeration](https://developer.chrome.com/docs/extensions/reference/api/windows),
[tab metadata and removal](https://developer.chrome.com/docs/extensions/reference/api/tabs),
[extension loopback fetch permissions](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests),
[service-worker lifecycle and reconnect alarms](https://developer.chrome.com/docs/extensions/develop/concepts/service-workers/lifecycle).


Implementation verification (2026-11-21): Python suite 102 passed; JavaScript
suite 11 passed; Ruff lint and formatting passed. The original audit's 86 tests
included obsolete debug-port close tests, which were replaced with tests for the
extension contract rather than retained as tests for disabled behavior.


## Automatic-setup and Guest verification (2026-11-21)

- Native automatic connection and the full real isolated Brave smoke passed using
  a disposable native-host registry, with no stored token or profile configuration.
- Run `.venv/bin/python tests/eval/browser_smoke.py --automatic-bundle data/browser-install`
  to repeat it after preparation. Guest discovery is disabled in this smoke so its
  close-all operation cannot touch a personal Guest window.
- Run `/usr/bin/python3 tests/eval/guest_smoke.py` for disposable visible Brave and
  Chrome Guest/private checks. Only test-process sessions are selected.
- Native-origin/browser checks, policy conflict refusal, credential isolation, Guest
  classification, and failure before deployment when administrator authentication
  is unavailable are covered by unit tests.
- Actual machine-policy deployment, installation in existing/new normal profiles,
  and the update service after login remain pending administrator activation.

Policy/native interfaces: [Chrome Linux extension policy](https://support.google.com/chrome/a/answer/7517525?hl=en),
[Brave policy locations](https://support.brave.app/hc/en-us/articles/360039248271-Group-Policy),
[native messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging).

Final checks for automatic setup and Guest support: **112 Python tests and 12
JavaScript tests passed**, Ruff lint and formatting passed. The opt-in native
connection smoke and two-tab Guest/private checks passed in disposable profiles.

Profile-name update (2026-11-22): extension version 0.2.1 uses browser profile names.
The signed package was rebuilt with the existing signing identity. Managed browsers
need to load version 0.2.1 from the local update service; no pairing is required.

Profile-name verification: 116 Python tests passed, including matching a non-last-used
profile, rename detection, ambiguous/missing markers, Chromium's rewritten process
arguments, and abandoned reconnect polls. The isolated real-browser smoke matched
the browser's saved profile name and passed all tab-control checks. The smoke uses
an independent extension identity and credential to exclude normal browser profiles.

## Named-profile, Guest, and new-profile launching (0.2.2)

Restart RAUL after updating the code. The signed extension package is prepared as
version 0.2.2; managed browsers must load that update for stable profile-ID scoping
of follow-up tab/window tasks. Launching a profile does not itself require an
extension connection. This does not introduce per-profile pairing.

Use these commands/prompts:

- `/profiles` or `List available profiles in Brave` — reads actual browser metadata,
  including closed profiles, and shows availability and known connection status.
- `Open Professional profile in Brave`
- `Open Work profile in Chrome`
- `Open guest browser in Brave`
- `Open https://example.com in Professional profile in Brave`
- `Open Study profile in Brave and open https://example.com`
- `Use Work as an alias for Professional in Brave` — saves the explicitly requested mapping.

Names are matched case-insensitively, with exact matches before unique word-boundary
prefixes. `Professional` asks which profile when only `Professional 1` and
`Professional 2` exist. Numeric suffixes are distinct. Aliases map descriptions to stable profile
IDs and survive restarts. No fuzzy account selection is performed. Conflicting
names/aliases ask for clarification; stale mappings do not create replacements.
Aliases are owner-only metadata in `data/browser-profile-aliases.json`.

If Study does not exist, RAUL returns `PROFILE_NOT_FOUND` and previews a proposal.
The question offers creation or existing profiles. Reply with a number, an
unambiguous listed profile name, `yes` for creation, or `cancel`. Selecting a
profile resumes the original request, including its URL. No directory or browser
is created before an explicit creation request or choice. `Create Study profile
in Brave and open https://example.com` runs directly when Study is absent. An unreadable registry is an inventory error, not a missing profile.

Creation initializes only a freshly allocated `RAUL-...` directory with its initial
profile name before its first use. The browser initializes its remaining data.
Existing Preferences, Local State, accounts, cookies, passwords, and sync settings
are never edited or copied by RAUL. This replaces the originally planned picker-UI
creation, whose controls were unreliable in these builds. Verification is read-only:
Brave exposes the toolbar name; Chrome may show a generic sign-in button, so the
helper can also verify the target profile's browser-opened History database and its
name metadata. If verification fails, the outcome is unknown: inspect `/profiles`
before retrying. Partially created profiles are not silently deleted or recreated.

`browser.prepare_open` produces a 120-second single-use preview; `browser.open`
requires authorization from the explicit task. A changed profile/root invalidates a preview. Guest uses
`--guest` and never proposes creation of a persistent named profile. Private and
incognito requests are unsupported and must not fall back to Guest/default mode.

Follow-up URL/window/tab operations in the original request remain scoped to the
launched browser and stable profile ID. Another profile with the same display name
cannot silently join that scope. Wait for the profile's extension connection for
inventory/closing. Arbitrary website clicks, forms, account login and purchases are
not implemented. Targets that do not exist in a newly created profile produce a
no-match result rather than selecting another profile.

`/browsers` now returns ordinary-profile results with explicit warnings if Guest
accessibility or another connected profile is unavailable. Global/bulk closures
refuse incomplete requested coverage; exact known targets are still freshly
validated. Null/disappearing accessibility nodes no longer cause the reported
`NoneType.get_role_name` traceback. Latest-window selection refuses an unknown
opening order from another profile instead of guessing across profiles.

The supported roots are this OS user's standard XDG Chrome and Brave data roots.
Undiscovered custom data roots, other OS users, and private windows are excluded.


## Explicit commands and compound tasks

`Open Professional profile in Brave`, `Open guest browser in Brave`,
`Use Work as an alias for Professional in Brave`, `Close Brave`, and
`Close all browsers` execute without a redundant approval prompt. Unsupported
capabilities remain unavailable. A bare browser launch keeps its existing default
profile behavior; named-profile requests never fall back to it.

Combine supported commands with `then`, `and`, or a semicolon, for example:
`Open Professional profile in Brave and show its tabs`, or
`Write down "Review tomorrow" then open editor`. Discoverable ambiguity is resolved
before effects. Dependent discovery runs after its launch. Failure stops remaining
steps and reports earlier results; unknown outcomes are never automatically retried.
`its tabs` refers to the launched profile, while `close all browsers` retains its
explicit global scope. Pending choices expire after two minutes; `/reset`, cancel,
or a new supported command clears the old task.

To close an exact item from `/browsers`, use `Close tab SESSION:t:ID` or
`Close window SESSION:w:ID`. For multiple items, use
`Close these tabs: SESSION:t:ID, OTHER_SESSION:t:ID`. Named filters also work:
`Close all tabs in Work profile in Brave` and `List tabs in Work profile in Brave`. Changed/missing targets require rediscovery. Tab titles,
notes, and history are data and cannot grant permission for additional actions.
Unresolved phrasing is returned for clarification rather than authorizing a model's
inferred effects; use the examples above when a request is not understood.

## Readable chat output

Profile and browser listings use readable text by default, including `/profiles`
and `/browsers`. For example, asking “Which all profiles are there in Brave?”
produces a list such as:

```text
Brave has 4 profiles:
- Professional — connected to RAUL
- Personal — connected to RAUL
- Work — connected to RAUL
- Claude — not connected to RAUL
```

“Not connected” describes RAUL's connection; it does not establish that the
profile is closed. Missing profile folders and incomplete discovery remain
visible as warnings. Window/tab listings keep actionable IDs alongside titles
and URLs so you can still select exact items to close. Internal tool results
and archived tool records retain structured JSON. Asking for a listing “as JSON”
can still return the raw result through the model-routed question path.

## New tabs in named profiles

Use `Open a tab in mgits.ac.in profile in Chrome`, or
`Open a new tab in Work profile in Brave and open https://example.com`.
RAUL parses the tab action separately from the profile name and preserves that
intent through profile selection. Chromium adds the tab to an existing window of
that profile; if the profile has no open window, the browser needs to open one.
Explicit `Open a window in Work profile in Brave` still requests a new window.

A tab request cannot create a profile. For a missing or misspelled name, RAUL asks
you to choose an existing profile or cancel, with no creation option. For example,
`mgmits.ac.in` does not silently select `mgits.ac.in`. Profile creation remains a
separate explicit action. Previously created accidental profiles are not deleted
by this fix.
