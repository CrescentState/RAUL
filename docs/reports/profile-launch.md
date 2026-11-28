# Profile launch verification

Date: 2026-11-23. See [implementation plan](../plans/profile-launch.md).

## Changes

- Added `browser.profiles`, `browser.profile_alias`, `browser.prepare_open` and
  confirmation-tier `browser.open`. Added `/profiles` and literal launch/alias routes.
- Profile metadata identifies existing closed/open profiles without depending on
  extension liveness. Name/alias conflicts and stale mappings fail without guessing.
- Launches preserve profile/Guest/URL modifiers. Missing profiles require explicit
  creation approval; corrupt metadata does not propose creation.
- New profile setup touches only a newly allocated directory, never live existing
  profile files. Browser-owned state verifies initialization; uncertain creation
  stops and consumes its plan. No login, sync or copying credentials is performed.
- Optional profile IDs now travel native host → extension → bridge → window tools.
  Extension 0.2.2 supports exact follow-up scoping across duplicate profile names.
- Guest null-node crashes produce clear unavailable-coverage status. Ordinary
  listings remain usable with warnings; incomplete bulk selection is refused.

## Verification

Final automated checks: **244 Python tests and 12 JavaScript tests passed**.
Ruff lint/format checks passed. The 26 new profile-launch tests passed.

- Real disposable Brave and Chrome: named launch, alias lookup, confirmed creation,
  requested-name verification and Guest launch passed.
- Real isolated extension/native/bridge smoke on an ephemeral port: profile name
  and stable profile ID matched; exact closing, stale/moved refusal, latest window,
  sibling/new-tab survival and close-all passed.
- Profile-specific unit tests cover creation denial, read-only staging, unavailable
  metadata, alias conflicts, URL validation, expired/reused plans, concurrent profile
  appearance, unknown creation, duplicate names, null frames, partial coverage,
  scoped continuation, private-mode refusal and owner-confirmed mapping.

Reproduce:

```sh
.venv/bin/python -m pytest -q
node --experimental-default-type=module tests/extension/control.test.mjs
.venv/bin/ruff check .
.venv/bin/ruff format --check raul tests
.venv/bin/python tests/eval/profile_launch_smoke.py
.venv/bin/python tests/eval/browser_smoke.py --automatic-bundle data/browser-install
```

Live checks use disposable data roots only. The bridge smoke uses a temporary
port and credential; the existing user chat on 8765 was not stopped. The signed
0.2.2 package was rebuilt with the existing identity for managed update delivery.

## Limits

- Restart RAUL to load backend changes; exact follow-up profile scoping requires
  extension 0.2.2. Policy/update delivery to normal profiles was not forced or
  independently certified by disposable tests.
- Existing user-root/account data was not modified for tests. Profile verification
  requires Linux accessibility and/or readable browser-owned process metadata;
  unsupported environments return unknown outcome rather than claiming success.
- Complex natural-language task interpretation remains model-driven. This does
  not add arbitrary website automation or guarantee every paraphrase is understood.
- Standard per-user data roots only; private/incognito and other OS users excluded.
