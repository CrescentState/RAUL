# Automatic ordinary-profile and Guest browser control

Implemented for the current Linux OS user:

- A persistent signing key produces a stable extension ID and signed CRX package.
- One installation registers a native host for Chrome and Brave, installs dedicated
  automatic-install policies, and enables a local signed-package update service.
- Ordinary profiles connect without token entry. New profiles receive the extension
  when policies and the local update feed are available. Browser/profile identity
  comes from the native parent and per-profile persistent extension storage.
- Guest windows use an AT-SPI system-Python helper. Only positive browser-toolbar
  Guest identification permits access. Private/incognito windows are excluded.
- Existing inventory, exact preview, confirmation, expiry, single-use close plans,
  and partial-failure reporting apply to both backends. Guest opening order is
  unknown; use exact window IDs for those selections.
- Installation preflights extension-policy conflicts and administrator access
  before deployment. Uninstall only removes RAUL-owned, unchanged files. The old
  development extension is blocked by the migration policy to avoid duplicates.

Verification: 112 Python tests, 12 JavaScript tests, lint and format checks passed.
Real disposable Brave verified automatic native connection and existing tab-control
scenarios. Real disposable Chrome and Brave verified Guest identification, stale
selection refusal, exact closing, sibling preservation, and private exclusion.

Deployment status: signed artifacts staged in `data/browser-install`. The attempted
system installation stopped at sudo's interactive-authentication requirement,
before deployment changes. Machine-policy installation, new-profile rollout, and
service startup after login remain unverified until activation.

See [setup, activation, and limitations](../guides/browser-control.md).
