# M1 stabilization checkpoint

Checkpoint date: 2026-11-23. Scope: [approved stabilization plan](../plans/m1-stabilization.md),
including the conversation-archive slice brought forward from M2. This does not
mean the full v1 PRD, voice milestones, or v2 privacy architecture are complete.

## Implemented and checked

- First-run passphrase confirmation, later unlock, encrypted records, safe legacy
  migration, stronger key derivation, ciphertext integrity failure and no reset.
- Durable request/action journaling before tool execution; outcomes afterward;
  unresolved executions remain unknown. Persistence failures stop processing.
- Real llama.cpp template/tokenizer contracts, effective server capacity, output
  reservation, whole-turn trimming, active-result preservation and answer checks.
- Keyword/date recall, source references, bounded/paginated excerpts, fresh
  confirmation after recall, stale-plan refusal and ambiguous-workflow guards.
- Lossless 30-day compaction with verified atomic replacement, size checks,
  continued reading/searching, daily sweep, owner inspection and deletion commands.
- Metadata-only decision/tool/turn/archive logging, unique action correlations,
  fail-stop audit handling and continued preservation of legacy logs.

## Verification evidence

The final tool-use run used the existing local Qwen model. GPU memory use of
5826 MiB was observed before the temporary verification server was stopped.
Earlier interrupted CPU-only attempts are not counted as completed scores.
These checks measure functional behavior, not the hardware latency/throughput NFRs.

| Check | Result |
| --- | --- |
| Python regression suite | 218 passed |
| JavaScript extension suite | 12 passed |
| Ruff lint and format checks | Passed |
| Scripted 50-case tool plumbing | 50/50; not model accuracy |
| Grounded source retrieval after restart/compaction | 20/20 |
| Local model tool/argument evaluation | 50/50 (100%) after literal-command routing fix |
| Local model grounded archived answers | 20/20, with matching source citations |
| Disposable Brave control smoke | Passed: names, discovery, exact close, stale/moved refusal, latest window, new-tab survival, close-all |
| Disposable Brave and Chrome Guest/private smoke | Passed: stale refusal, exact tab close, sibling preservation, incognito exclusion |

Reproduce with:

```sh
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/ruff format --check raul tests
node --experimental-default-type=module tests/extension/control.test.mjs
.venv/bin/python tests/eval/tool_use_eval.py
.venv/bin/python tests/eval/tool_use_eval.py --live
.venv/bin/python tests/eval/archived_recall.py
.venv/bin/python tests/eval/archived_recall.py --live
```

`--live` requires the local model. The tool evaluation replaces every real tool
implementation with a simulator; no personal files, desktop apps, audio levels
or real tabs are changed. Its metric checks integrated first-action routing (including deterministic routes)
and the required argument subset. Only the first model decision is live; subsequent
unscored dialogue is simulated, and the fixture clock is frozen within the run.
It is not unrestricted end-to-end task success or free-form answer accuracy. Scripted mode checks plumbing
and must never be presented as model accuracy. Archived-answer cases require both
a correct answer fact and a citation to the appropriate retrieved source.

Browser smokes use disposable profiles and separate credentials/identities;
Guest selection is restricted to test process IDs. Normal browser deployment,
policy rollout and extension update behavior are not certified by these tests.

## Limits

- Model evaluations cover a small curated sample. Their scores do not guarantee
  correct answers to arbitrary historical questions or perfect workflow replay.
- Compression preserves stored records, not hidden model reasoning or arbitrary
  terminal control commands. Tiny records may remain uncompressed when smaller.
- Lexical retrieval has no semantic embeddings. Unknown/ambiguous workflows need
  owner clarification; lost passphrases cannot be recovered by RAUL.
- New archives protect payloads at rest. Prior plaintext copies/backups and
  pre-existing audit logs remain outside that protection. Python process memory
  is not guaranteed to be securely zeroed, and a compromised unlocked machine
  is outside this encryption guarantee.
- Hardware latency/resource targets, long-duration daily use, full memory/voice,
  and v2 zone isolation/encrypted audit storage remain later acceptance work.

## Date and note routing follow-up — 2026-11-23

The [original diagnostic rerun](m1-date-notes-baseline.json) scored 44/50 and
confirmed the five reported date/note failures returned `answer` without invoking
a tool. It also exposed the same failure for “Increase volume by 5 percent”. The
older checkpoint's 45/50 remains historical evidence, not a guarantee of stability.

Literal single-action date/time and note commands now select their tools through
normal validation, permissions, pre-execution archive journaling and auditing.
Note bodies are copied without model paraphrasing. Empty notes ask for content;
compound, negated, hypothetical, and ambiguous requests retain model routing.
Explicit numeric relative volume changes also use the direct route. Existing
volume range validation remains enforced; no absolute-volume capability was added.

The original 50 prompts and strict argument requirements were unchanged. The
[final result](m1-tool-use-results.json) passes 50/50 and records expected versus
actual actions/arguments and routing source for every case. All original failures
are resolved. Follow-up dialogue is still simulated; this score is integrated
first-action/argument accuracy, not general model reasoning accuracy. Tests use
simulated tools; actual notes-file checks use temporary directories only.

Verification: 218 Python tests, 12 JavaScript extension tests, Ruff lint and format
checks passed. The 51 literal-routing tests cover additional content, Unicode,
punctuation, whitespace, quotes, line breaks, blank notes, compound requests,
missing tools, permission denial, archive/tool failure, symlink guards and relative
volume validation. The temporary model server used for this check was stopped.

## M1 reliability and privacy gate — 2026-11-28

Closing the final M1 reliability and privacy gate.

- Notes taken through the normal tools now remain in the owner's private local file
  (`data/notes/notes.md` by default) across chat-session restarts. The automatic startup migration
  of the active notes file into the encrypted archive was removed, and the legacy migration helper
  remains available without being invoked during normal session startup.

- The local model endpoint is loopback-only. Configuration load validates `llm.base_url` and
  accepts only `http` loopback endpoints (`localhost`, `127.0.0.1`, or `::1`) with an explicit port.
  Remote hosts and insecure or unexpected schemes fail configuration load with a clear `ConfigError`.

Verification: regression tests cover note persistence across restart and accepted versus rejected
loopback endpoints; the Python suite, Ruff checks, and the JavaScript extension suite pass.

## Checkpoint outcome

The approved stabilization batch passed its implementation and verification gates.
The temporary model server was stopped after verification. No normal browser
profile was used as a test target. The next work is the remaining M2 personal-fact
memory capability; full v1 and v2 remain incomplete.

The M1 reliability and privacy gate is closed with these two behavior fixes: notes remain in
their private local file across restarts, and the LLM server must be loopback-only.
