# Current project state and decisions

Updated: 2026-11-28.

This is the current reference for confirmed owner preferences, delivered work,
and the next roadmap step. Historical reports retain the evidence and limitations
that applied when they were written.

## Owner preferences and product constraints

- RAUL is a private, local Linux assistant. Its model endpoint is loopback-only;
  remote-model support is out of scope.
- The assistant addresses the owner as `Sir` unless configuration changes it.
- Ordinary notes remain in the private local notes file across restarts. RAUL must
  not silently move or delete that active file.
- Browser control is deliberately narrow: inventory, explicit launch, and exact,
  stale-safe tab/window closing. It does not inspect page bodies or automate web-app
  content.
- System media control is a later expansion. If brought forward, it is limited to
  local MPRIS playback controls (status, play/pause, next, previous); WhatsApp
  reading or sending is a separate, confirmation-gated feature.

## Delivered work

### M0 foundations

- The local Qwen3-8B Q4_K_M model was selected after the recorded benchmark.
- The documented local runtime uses llama.cpp on `127.0.0.1:8080`.

### M1 text assistant and reliability gate

- Terminal chat, persona, typed tool routing, notes, timers, system controls,
  browser profile/tab controls, audit logging, and configuration are implemented.
- Conversation history is encrypted at rest with passphrase unlock/keyring support,
  action journaling, bounded recall, and lossless compaction.
- Browser close actions use fresh, expiring selections and revalidate targets before
  closing. Private/incognito windows are excluded.
- The M1 follow-up preserves notes across session restarts and rejects non-loopback
  model URLs during configuration loading.

## Verification status

- Focused M1 follow-up tests: 17 passed.
- Ruff: passed.
- Browser-extension tests: 12 passed.
- Full Python suite in the constrained workspace: 355 passed; the one loopback
  bridge test could not bind a local socket because the sandbox forbids it. Run that
  test on a normal desktop before treating the M1 gate as fully verified there.
- Historical live-model and disposable-browser evidence is recorded in the
  [M1 checkpoint](reports/m1-stabilization-checkpoint.md).

## Next: M2 personal memory

M2 is the active roadmap milestone. It should build on the existing encrypted
archive rather than create a plaintext parallel store.

- Infer durable preferences, habits, and task-relevant facts from normal
  conversations and completed tasks.
- Save high-confidence, low-risk facts automatically to a review inbox.
- Keep uncertain inferred facts as candidates until a second independent
  conversation or task corroborates them.
- Preserve a source reference and confidence for every stored fact; provide owner
  controls to review, edit, delete, reject, search, list, and export memories.
- Use local embeddings and relevance retrieval to inject only applicable facts into
  the active conversation context.
- Add a 30-case recall evaluation with a 90% minimum success target.

### Pending M2 policy

The sensitive-memory rule is intentionally undecided: health, finances, religion,
politics, passwords, and relationship details must not be automatically saved until
the owner chooses whether explicit approval is required for each such memory.

## Later roadmap

- **M3:** push-to-talk speech input/output.
- **M4:** wake word, hotkeys, and login services.
- **M5:** selected expansions, including media control, file search, calendar,
  Home Assistant, barge-in, and optional persona tuning.
- **M6–M8:** stronger privacy zones, local knowledge, and isolated internet/system
  capabilities as described in the v0.2 design documents.
