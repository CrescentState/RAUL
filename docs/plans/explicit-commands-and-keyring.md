# Explicit commands and desktop archive unlock

Implemented checkpoint, 2026-11-24. This supersedes the older blanket confirmation
rules in the profile-launch and M1 stabilization plans.

- [x] Resolve current owner commands into exact tool/action arguments; bind direct
  authorization to those arguments and retain blocked tools, validation, archive
  journaling, audit events, and single-use browser plans.
- [x] Execute clear requests without redundant approval. Handle supported compound
  commands in order, preflight discoverable conflicts, and stop remaining steps on
  failure without repeating uncertain effects.
- [x] Prefer exact profile names and aliases, then unique word-boundary prefixes.
  Ask for actual profile/window/tab choices on ambiguity, retaining the original
  task and URL. Missing-profile creation needs an explicit request or choice.
- [x] Expire selections after two minutes; reset/cancel clears them. Revalidate
  selected profile metadata and tab snapshots; preserve newly added tabs.
- [x] Unlock chat/history archives through desktop Secret Service after a first
  successful passphrase unlock. Bind keys to the archive and key generation, fall
  back to hidden passphrase input, and support forgetting the remembered key.
- [x] Cover command compatibility, exact scope, injection, interruption, keyring
  failures/recovery, and disposable desktop/browser smoke checks.

Implementation reuses exact-command routing and adds only the pending task runner
and a system-Python GI helper. No new dependencies, extension protocol change,
per-profile pairing, browser account login, or voice authentication were added.

See [verification report](../reports/explicit-commands-and-keyring.md),
[browser examples](../guides/browser-control.md), and
[archive unlock](../guides/conversation-history.md).
