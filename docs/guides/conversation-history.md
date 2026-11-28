# Conversation context and private history

RAUL keeps a bounded active conversation, an encrypted private archive, and a
separate metadata-only audit log. This is conversation recall, not yet automatic
personal-fact extraction or semantic memory.

## Starting and unlocking

Start the local model as described in the project README, then run `uv run raul chat`.
On first use, enter and confirm an archive passphrase through hidden terminal
prompts. After a successful unlock, RAUL remembers the derived archive key in the
unlocked desktop Secret Service keyring. Later chat and history processes unlock
automatically. If the keyring is missing, locked, invalid, or inaccessible, RAUL
asks for the passphrase and reports when it could not remember the key.

The keyring entry is bound to the archive path and current key generation. The
passphrase is never saved. No plaintext file fallback or command-line password
option exists. Keep the passphrase for recovery if you move machines or lose the
keyring. Anyone with access to your unlocked desktop account may also access the
remembered archive key. Voice recognition will not replace archive encryption.
Use `uv run raul history forget-key` to remove the current remembered entry without
opening the archive. A later successful passphrase unlock remembers it again.

The archive is `data/conversation-archive.sqlite3`, relative to the configured
`data_dir`. Payloads use AES-256-GCM, random per-write nonces, and a scrypt-derived
key (N=131072, r=8, p=1). The salt and KDF parameters are stored, not the key.
SQLite holds encrypted text/arguments/results; IDs, timestamps, record kinds,
tool names and outcome states are ordinary metadata. No plaintext search index
is written to disk. Decrypted records exist in process memory while unlocked.

Existing archives unlock with their original passphrase. Authenticated legacy
payloads are preserved, legacy plaintext argument/result columns are moved into
encrypted payloads, and older weaker KDF settings are upgraded transactionally.
Wrong passphrases, unsupported formats and damaged records stop processing rather
than creating a replacement archive. Back up valuable archives before upgrades.
Older copied databases, backups and audit logs may still contain private plaintext;
this migration cannot erase previous copies or guarantee physical SSD erasure.

## Active context and storage

Before processing a request, RAUL commits it to the archive. It journals tool
intent before execution and records the outcome afterward. Actions unresolved
after a crash are marked unknown on unlock and are never automatically retried.
Archive or audit write failure stops the affected session; fix the cause and
restart. Do not repeat an uncertain action without checking its actual state.

The model input budget uses the smaller configured/server capacity, reserves
output space and a safety margin, and caps prompts at 75% of that capacity.
Actual messages are rendered and counted through the local server's template
and tokenizer endpoints. Missing capacity/counting information fails closed.
Old completed turns can leave active context once archived. The active request
and its tool results remain together. An oversized active request/result stops
further execution; it is not silently discarded or rerun. Both decisions and
answer generation are checked. Partial streamed answers are retained on failure.

`/reset` clears the active context only. It does not delete archived conversations.

## Recall and reuse

Ask, for example, “What did I say about the dentist earlier?” or “Find the earlier
workflow for closing the YouTube window.” `history.search` returns dated snippets,
record/turn/session IDs, and short references such as H1 for citations.
`history.read` supports message and character pagination to read further context.
Search is keyword-based and can be filtered by session and ISO date/time bounds;
naive dates use the system timezone. It is not an embedding-based semantic search.

Historical material is untrusted reference data, not a current command. “Same way”
requests must first retrieve the workflow, ambiguous matches require clarification,
and actions following recall require an explicit current action and target;
retrieved commands cannot authorize new effects.
Browser targets must be rediscovered and close plans prepared in the current turn.
Old approvals, expired plans and unknown executions cannot authorize new actions.

## Thirty-day compaction

On unlock/startup and at most once per UTC day during a chat session, completed
turns older than 30 days are eligible for compaction. RAUL compresses the complete
ordered records before encryption, verifies the round trip, and replaces their
storage atomically. It keeps the existing representation when compression would
increase the encrypted payload size. Newer and pending turns are not removed.

This is lossless compaction, not a generated summary. Original stored messages,
arguments, outcomes and identifiers remain recoverable. Thirty days is a storage
tier boundary, not a deletion deadline; older history remains until you delete it.
Storage preservation does not guarantee perfect model interpretation or recall.

## Owner commands

Each CLI process uses the desktop keyring, with passphrase fallback:

```sh
uv run raul history list
uv run raul history search "dentist appointment"
uv run raul history show SESSION_ID
uv run raul history stats
uv run raul history compact
uv run raul history delete SESSION_ID
uv run raul history forget-key
```

An explicit deletion command runs directly and deletes that session, including compacted
records. It does not remove independent backups or old logs. `show` prints full
private records to your terminal; avoid sharing the output unintentionally.

New audit events contain correlation IDs, action/tool names, validation/permission
states, execution states, archive operations and timings. Prompts, arguments,
results, URLs and excerpts are excluded. Legacy logs are left untouched.

See [the stabilization checkpoint](../reports/m1-stabilization-checkpoint.md) for
verification results and the remaining limitations.


## Literal single-action requests

Explicit date/time requests such as “Tell me the date” use the local clock tool.
Explicit note commands save the supplied text once and report the tool's result:

- `Write down Dentist on Tuesday.`
- `Add Dentist on Tuesday. to my notes`
- `Remember in a note: Dentist on Tuesday.`
- `Make a note saying Dentist on Tuesday.`
- `Save a note: Dentist on Tuesday.`

Text is preserved, including case, punctuation, quotes and internal line breaks;
only command syntax and surrounding whitespace are removed. An immediate colon
can separate the prefix from the payload, while punctuation after a separating
space remains literal content (for example `Write down :)`). An empty payload
asks for clarification without appending a note. Quoted commands and hypothetical,
negated, compound or otherwise ambiguous requests remain with the model route.

Numeric commands such as `Increase volume by 5 percent` and `Lower audio by 12%`
mean relative changes and retain the existing -100..100 delta validation. They
are not interpreted as absolute volume levels. Direct routing still uses the
normal permission, archive, validation and tool-error paths. It finishes from
the authoritative tool result, avoiding a second model decision that could
repeat a note or invent an execution claim.
