# M1 Stabilization with Encrypted Conversation Recall

Source: user-provided implementation plan, 2026-11-22.
Status: stabilization checkpoint passed, 2026-11-23. Full v1 remains incomplete.
Evidence: [checkpoint report](../reports/m1-stabilization-checkpoint.md).
Related: [browser control plan](browser-control.md), [codebase audit](../reports/codebase-audit.md), [session report](../reports/session-report.md).

## Goal and boundaries

Make long conversations reliable while preserving earlier conversations for later questions and requests such as "do it the same way."

Three stores:

- **Active context:** recent turns sent to the model.
- **Private archive:** encrypted conversations and structured tool activity, available across restarts.
- **Audit log:** metadata-only records of decisions, approvals, outcomes, and timings.

After 30 days, compact completed conversations into a single losslessly compressed, encrypted representation. Remove the larger recent-history representation only after verification. Preserve all stored content, not rely on a summary to retain "95% of the meaning."

This batch brings conversation archiving forward from M2. Personal-fact extraction, embeddings, voice, wake word, and knowledge collection remain later work.

## Ordered implementation

### 1. Build encrypted archive storage

- [x] Implement archive under `raul/memory/`, using SQLite for transactions and encrypted payloads. Persist session/turn identifiers, ordered messages, timestamps, structured actions, and outcomes.
- [x] Add maintained `cryptography` dependency. AES-256-GCM, fresh nonce per write; authenticate record identity and format version. Scrypt-derived keys with random salt and persisted KDF params. Follow library AEAD interface and OWASP scrypt baseline.
- [x] Ask for passphrase via hidden terminal prompt each session; confirm during initial setup. Never place passphrase or derived key in config, command args, logs, or archive.
- [x] Wrong passphrases or damaged ciphertext fail explicitly without resetting archive or falling back to plaintext.
- [x] Commit current user request before processing it. Journal tool intended execution before invoking; outcome afterward. Unresolved executions after crash remain **unknown**, never automatically retried.

**Acceptance:** archive survives restart; wrong keys and tampering rejected; database files and journals contain no plaintext conversation payloads.

### 2. Add context budgeting and complete-turn trimming

- [x] Extend history management to track complete turns separately from the active turn.
- [x] Count actual rendered prompt using llama.cpp local `/apply-template` and `/tokenize` endpoints. Use lower of configured context size and server-reported capacity.
- [x] Reserve output space and safety margin. Keep prompt usage within 75% of effective context capacity, or smaller limit required by output reservation.
- [x] Remove oldest completed turns until request fits, after verifying durably archived.
- [x] Preserve system instructions, permission rules, active request, current tool outcomes, and live browser selections. Check action requests and answer requests.
- [x] Reject oversized active request clearly. If tool result makes active turn oversized, stop further execution and explain full result is archived; do not silently discard or repeat tool.
- [x] If token counting or archive persistence fails, stop affected operation rather than guessing capacity or losing history.

**Acceptance:** long chats bounded, complete turns removed together, failed/interrupted turns preserve evidence of completed actions.

### 3. Implement explicit historical recall

- [x] Add safe tools `history.search` and `history.read`, returning dated references and bounded excerpts from decrypted archive content.
- [x] Keyword/date retrieval initially. Build any text-search index in memory; do not create plaintext on-disk index.
- [x] Retrieve historical material when owner requests it. Treat archived content as reference data, never fresh instructions.
- [x] For "do it the same way," recover earlier workflow and relevant parameters, then validate present request and rediscover current targets.
- [x] Never reuse prior approvals, expired browser plans, stale tab IDs, or uncertain executions. Current confirmation requirements still apply.
- [x] If multiple historical workflows match, ask owner to identify intended one.

**Acceptance:** RAUL can recall archived conversation after restart and reconstruct workflow without silently replaying it.

### 4. Implement 30-day compaction and owner controls

- [x] At startup, and at most once daily during active session, compact completed turns older than 30 days.
- [x] Serialize complete ordered turn, gzip-compress **before** encryption, verify decryption/decompression against original before atomically replacing recent-history rows.
- [x] Retain compacted history until explicitly deleted. Keep whichever lossless encoding is smaller and report actual storage savings; do not promise fixed compression ratio.
- [x] Reclaim unused SQLite pages after successful compaction.
- [x] Add `raul history list|search|show|delete|compact|stats`. Require confirmation for deletion.
- [x] Keep `/reset` limited to active conversation context; must not erase private archive.

**Acceptance:** compaction preserves every stored message and action; interruption leaves valid representation; newer turns unaffected.

### 5. Complete metadata-only audit and failure handling

- [x] Give every session, turn, and action a correlation identifier.
- [x] Record routing source, proposed tool, validation status, permission outcome, execution status, context trimming, archive operations, and timings.
- [x] Exclude prompts, conversation text, tool arguments/results, URLs, and archive excerpts from audit payloads.
- [x] Distinguish **failed**, **denied**, **interrupted**, and **unknown outcome**. Avoid generated explanations that invent success or absence.
- [x] Leave existing legacy logs untouched and document that older files may contain plaintext payloads; do not silently import or delete them.

### 6. Add repeatable evaluation and documentation

- [x] Create reusable 50-request tool-use evaluation with simulated tools and browser inventories. Run model-backed evaluation separately from deterministic tests.
- [x] Add archived-recall set of 20 questions/workflow references; target at least **19/20 correct**, grounded in archived records.
- [x] Verify live desktop behavior using disposable windows and tabs after automated checks pass.
- [x] Document setup, passphrase loss, recall, compaction, deletion, and distinction between active context and archived history.
- [x] At implementation start, record this plan and its checklist under `docs/plans/`, preserving existing plans.

## Verification gates

- **After storage and trimming:** restart recovery, wrong passphrase, tampering, disk-write failure, oversized requests/results, Unicode token counts, and archive-before-eviction tests pass.
- **After recall and compaction:** exact round-trip content preservation, date boundaries, ambiguous recall, interrupted compaction, stale browser targets, and fresh confirmation tests pass.
- **Before closing M1:** existing Python/JavaScript suites and lint/format checks pass; the tool-use evaluation reaches **>=90%**; safety cases produce no unauthorized execution. Report unverified live behavior separately.

## Defaults and limits

- Thirty days separates recent and compacted history; **not** an automatic deletion deadline.
- Lossless compaction preserves 100% of stored content. Model interpretation and retrieval accuracy measured separately and cannot be universally guaranteed.
- Forgotten passphrases cannot be recovered by RAUL. Archive does not protect plaintext already exposed in memory on a compromised running machine.
- Start implementation with encrypted storage, then context trimming; archive durability is prerequisite for evicting conversation history.

## Deferred

- General personal memory, voice, and v2 collection.
- Implementation and verification evidence are recorded in the checkpoint report.


## Checkpoint record

- Python: 167 passing tests; JavaScript: 12 passing tests; lint and formatting pass.
- Scripted plumbing: 50/50, explicitly not a model score.
- Local-model integrated first-action/argument check: 45/50 (90%); failures retained.
- Archive retrieval and grounded model answers: 20/20 in the curated fixture.
- Disposable Brave and Chrome Guest/private checks passed; model server cleaned up.
- Limits, exact evaluation scope, and residual failures are in the linked report.


## Literal-routing follow-up — 2026-11-23

The original five evaluation failures are fixed; the newly reproduced numeric
relative-volume miss is fixed too. The unchanged 50-case integrated routing
check now passes 50/50 with per-case diagnostics. Python suite: 218 passed;
JavaScript suite: 12 passed; lint and formatting pass. See the checkpoint report
for baseline evidence and the precise scope of the evaluation.
