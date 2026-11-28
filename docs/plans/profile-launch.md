# Profile-aware launch and confirmed creation

Implemented: browser profile inventory, exact names and owner-confirmed aliases,
preview/open plans, Guest mode, missing-profile creation confirmation, URL
continuation, stable profile IDs and scoped follow-up window/tab operations.

Read-only discovery covers ordinary profiles under the current user's standard
XDG Chrome and Brave roots. Corrupt/absent metadata is not treated as an empty
registry. Missing targets yield a creation proposal; launch plans expire after
120 seconds and are single-use. Existing launch permissions and archive/audit
paths remain enforced. Private/incognito mode is excluded.

Creation implementation adjustment: the browser picker UI did not expose reliable
controls in disposable probes. Instead, after approval only, initialize the name
in a never-opened new profile directory, let the browser initialize it, and verify
browser-owned state. Never edit live existing profile files or copy account data.
Unknown outcomes are not automatically retried or rolled back by deleting profiles.

Guest discovery guards absent/disappearing nodes. Partial listings return explicit
coverage warnings; bulk closure requires complete requested coverage. Stable IDs
in extension 0.2.2 distinguish duplicate names and different data roots.

Evidence and limitations: [profile launch verification](../reports/profile-launch.md).
Usage: [browser guide](../guides/browser-control.md).

Checkpoint: 244 Python tests, 12 JavaScript tests, lint/format checks, and the
disposable profile-launch and connection/control smokes passed.
