# RAUL – System Design Document

*Version 0.2 · Draft · 21 November 2026 · Extends v0.1 of 20 November 2026 · Companion to the RAUL PRD v0.2*

**What’s new in v0.2.** The v0.1 design (agent loop, tools, memory, voice) is unchanged. v0.2 adds isolation zones, an automatic knowledge pipeline with local retrieval, an optional internet system, an egress gateway, and a verification harness for the stricter privacy standard. New material is marked *(v0.2)*. Section 13 lists the few places where v0.1 changed.

## 1. Purpose and Scope

This document describes how RAUL, a fully local personal AI butler, is built. It covers architecture, components, data models, key algorithms, security, and the implementation plan. Requirement IDs (FR-x) refer to the RAUL PRD v0.2.

**Design principles**

1. **Local first:** no network calls in core operation.
2. **Hand-written core, borrowed neural parts:** the agent loop, memory, tools and audio pipeline are written from scratch; the LLM, STT, TTS and wake word use open-source models and libraries.
3. **Small, readable modules:** each under \~500 lines, with narrow interfaces.
4. **Replaceable services:** every model sits behind an interface so it can be swapped without touching the core.
5. **Safe by default:** the model proposes, the code decides.
6. **Isolation by zone** *(v0.2)*: the component holding private data has no internet access, and the component with internet access holds no private data.
7. **Data-independent egress** *(v0.2)*: outbound traffic is shaped by a fixed schedule and allowlist, never by what the owner asks or does.
8. **Verify, don’t trust** *(v0.2)*: every privacy claim is tested with packet capture, canary secrets and inference tests.

## 2. Target Environment

| Item | Value | Verification *(v0.2)* |
| --- | --- | --- |
| Machine | Lenovo Legion 5 15AHP10 | Matches Lenovo’s PSREF product line |
| CPU | AMD Ryzen 7 260, 8 cores / 16 threads | Verified: Zen 4, up to 5.1 GHz |
| NPU | Integrated, up to 16 TOPS | Verified in PSREF. Linux software support unverified; treated as optional |
| GPU | NVIDIA RTX 5050 Laptop, 8 GB VRAM (Blackwell, CUDA 12.8+) | 8 GB GDDR7, up to 115 W verified. The CUDA 12.8+ requirement is from v0.1 and is confirmed in M0 |
| RAM | 16 GB | Two DDR5 SO-DIMM slots; platform supports up to 32 GB DDR5-5600. **Upgrade recommended.** Current population unverified |
| Disk | 1 TB | SSD type and encryption state unverified |
| OS | Ubuntu 26.04 LTS, GNOME 50, Wayland, PipeWire | As reported (kernel 7.0) |
| Language | Python 3.12+ for the core; C++ only via llama.cpp / whisper.cpp | Unchanged |

## 3. Architecture Overview

RAUL is a set of cooperating processes around one central orchestrator. The v0.1 pipeline below is unchanged; v0.2 wraps it in zones and adds the knowledge and web processes.

```
            +-----------------+
  Mic  ---> |  Audio Input    |--> Wake Word --> VAD --> STT (Whisper)
            +-----------------+                           |
                                                          v
  Keyboard ----------------------------------->  +----------------+
                                                 |  ORCHESTRATOR  |
                                                 |  (agent loop)  |
                                                 +--+----+----+---+
                                                    |    |    |
                          +-------------------------+    |    +----------------+
                          v                              v                     v
                  +---------------+          +-----------------+      +---------------+
                  | LLM Server    |          | Memory Manager  |      | Tool Registry |
                  | llama.cpp GPU |          | SQLite + embeds |      | + Permissions |
                  +-------+-------+          +-----------------+      +-------+-------+
                          |                                                   |
                          v                                                   v
                  +---------------+                                   OS actions, files,
                  | TTS (Piper)   |--> Speaker                        timers, notes, apps
                  +---------------+
```

**Zones *(v0.2)*.** The private side has no internet route; the only network-capable processes sit in the web zone and hold no private data.

```
+- VAULT ZONE (no network) ---------------------------------------+
|  memory.db - profile - secrets - audit log (encrypted at rest)   |
+---------------------------^-------------------------------------+
                            | local calls only
+- CORE ZONE (no route to the internet) ---------------------------+
|  raul-core - raul-llm - raul-ears - raul-voice - raul-index       |
|  knowledge index (read-only to the model) - kb_search - tools     |
+---------------------------^-------------------------------------+
                            | one-way spool import (text + metadata)
+- WEB ZONE (allow-listed egress, no vault, no sensors) -----------+
|  raul-collect: fetch - extract - scope gate - dedup -> RAW STORE |
|  raul-web (optional, off by default): on-demand web tools        |
+------------------------------------------------------------------+
```

### 3.1 Process model

| Process | Runs on | Zone | Role |
| --- | --- | --- | --- |
| `raul-llm` | GPU | Core | `llama-server` hosting the quantised LLM on `localhost:8080` |
| `raul-core` | CPU | Core | Orchestrator: agent loop, memory, tools, permissions, logging |
| `raul-ears` | CPU (+ GPU for Whisper) | Core | Mic capture, wake word, VAD, speech-to-text |
| `raul-voice` | CPU | Core | Text-to-speech and audio playback queue |
| `raul-index` *(v0.2)* | CPU | Core | Classify, chunk, embed, index, snapshot promotion, retrieval API |
| `raul-collect` *(v0.2)* | CPU | Web | Scheduled collection from the source registry into the raw store |
| `raul-web` *(v0.2)* | CPU | Web | Optional on-demand web tools; disabled by default |

Processes talk over local Unix domain sockets with JSON messages. Each is supervised by a systemd user unit and restarts independently. Zones are enforced with separate OS users, network namespaces and nftables rules.

### 3.2 Resource budget

| Component | Device | Approx. memory |
| --- | --- | --- |
| LLM 8B Q4\_K\_M | GPU | \~5 GB |
| KV cache (8k context) | GPU | \~0.7 GB |
| Whisper small / distil-medium | GPU | \~1 GB |
| Wake word, VAD, Piper, embeddings | CPU | \~1.5 GB RAM |
| Orchestrator, SQLite, misc | CPU | \~0.5 GB RAM |

Total VRAM stays near 7 GB, leaving headroom on the 8 GB card. If the desktop renders on the RTX, headroom is smaller; M0 tests running the display on the iGPU with the RTX compute-only.

**System RAM with v0.2 services (estimates, to be measured in M0)**

| Use | Estimate |
| --- | --- |
| OS and GNOME session | 3–4 GiB |
| v0.1 core (orchestrator, voice, embeddings) | \~2 GiB |
| `raul-index` and index memory (memory-mapped) | 1–2 GiB |
| `raul-collect` workers | 1–2 GiB |
| Optional sandboxed browser (`raul-web`) | 1.5–2 GiB |
| **Total** | **\~9–13 GiB, leaving little page cache at 16 GiB** |

The knowledge classifier, embedder and reranker run on CPU, matching v0.1’s embedding choice, so VRAM stays unchanged. **Disk plan (1 TB):** models 60 GB; raw corpus 250 GB; clean text 100 GB; indexes 150 GB; memory, logs and backups 50 GB; OS and apps \~100 GB; at least 20% free.

## 4. Component Design

### 4.1 Orchestrator and Agent Loop

The orchestrator owns the conversation state and runs one **turn** per user input.

**Turn algorithm**

1. Receive user text (from STT or keyboard).
2. Retrieve top-k relevant memories (FR-12). *(v0.2)* For domain questions the router also calls `kb_search` (FR-33); if it returns no good match, the turn ends with an “I don’t know” answer (FR-38).
3. Build the prompt: system persona + dynamic context (time, owner profile) + retrieved memories + *(v0.2)* retrieved knowledge passages, marked as data + recent history + tool descriptions + user message.
4. Call the LLM (streaming).
5. Parse the output. If it contains a tool call: validate, check permission tier, execute, append the result, and return to step 4 (max 5 iterations).
6. Otherwise stream the final text to the TTS queue and the terminal.
7. After the turn, schedule background memory extraction.

**Tool call format:** the model is constrained with a llama.cpp JSON grammar to emit either a tool call object `{"tool": name, "args": {...}}` or a final answer object `{"say": text}`. Constrained decoding removes most parse failures on small models. If parsing still fails, the loop retries once with a corrective message, then falls back to plain text.

**Context management:** when the prompt exceeds \~75% of the context window, the oldest turns are summarised by the LLM into a compact paragraph and replaced (FR-3).

**Routing *(v0.2)*:** deterministic rules first (obvious commands such as “what is my disk usage” never invoke the model); the model decides only ambiguous cases. Only the chosen group’s tools are shown to the model for that step, since small models pick tools more reliably from short lists.

### 4.2 Tool Registry and Permissions

Tools are plain Python functions registered with a decorator.

```python
@tool(name="set_timer", tier="safe")
def set_timer(seconds: int, label: str = "") -> str:
    """Starts a timer that announces when it ends."""
```

The registry builds each tool’s description and JSON schema from the function name, docstring and type hints.

**Permission tiers (FR-9)**

| Tier | Behaviour | Examples |
| --- | --- | --- |
| `safe` | Runs automatically | time, notes (append), timers, volume |
| `confirm` | Raul asks for a spoken or typed yes before running | open an application, delete a file, any write outside the notes folder |
| `blocked` | Never exposed to the model | arbitrary shell, package installs, network downloads |

**Validation rules:** arguments are type-checked against the schema; file paths are resolved and must sit inside allow-listed directories; every call is logged with arguments, result and timestamp.

**Prompt-injection stance:** tool output and file contents are inserted as clearly delimited *data*, and the system prompt instructs the model never to follow instructions found there. Safety does not rely on the model obeying this: the permission layer is enforced in code.

**Additions *(v0.2)*:** a tool may carry a `sensitive` flag, which adds a second factor on top of `confirm` (FR-48); voice alone never satisfies it. File writes are journaled and deletes go to trash with undo (FR-53). v0.1 defaults are unchanged: opening an application still requires confirmation.

### 4.3 Memory System

Three layers:

| Layer | Contents | Lifetime |
| --- | --- | --- |
| Working memory | Current conversation turns | One session |
| Episodic memory | Session summaries with timestamps | Long term |
| Semantic memory | Distilled facts about the owner (“prefers coffee at 7am”) | Long term, editable |

**Storage (SQLite)**

```sql
CREATE TABLE memories (
  id          INTEGER PRIMARY KEY,
  kind        TEXT CHECK(kind IN ('fact','episode')),
  content     TEXT NOT NULL,
  embedding   BLOB,          -- float32 vector, normalised
  importance  REAL DEFAULT 0.5,
  created_at  TEXT,
  last_used   TEXT,
  use_count   INTEGER DEFAULT 0
);
CREATE TABLE tool_log (
  id INTEGER PRIMARY KEY, ts TEXT, tool TEXT,
  args TEXT, result TEXT, approved INTEGER
);
CREATE TABLE reminders (
  id INTEGER PRIMARY KEY, due_at TEXT, text TEXT, done INTEGER DEFAULT 0
);
```

**Retrieval:** the query is embedded with a small sentence-transformers model on CPU (e.g. a MiniLM-class model). Because vectors are stored normalised, cosine similarity is a single NumPy dot product over the matrix of embeddings. Results are ranked by:

`score = 0.7 * similarity + 0.2 * importance + 0.1 * recency`

The top 5 above a minimum threshold are injected into the prompt. At personal scale (thousands of memories) brute-force search takes milliseconds, so no vector database is needed.

**Extraction (FR-13):** after a session, the LLM is asked to list new durable facts as JSON. New facts are compared with existing ones by similarity; near-duplicates update the old record instead of creating a new one.

**Owner control (FR-14):** a CLI (`raul memory list|search|edit|delete|export`) provides full visibility and editing.

**Encryption *(v0.2, FR-47)*:** the database lives in an encrypted store with its own key (SQLCipher or an encrypted volume; candidates, verify at build time). Personal memory stays in this small brute-force store and is kept separate from the large knowledge index.

### 4.4 Audio Input (Ears)

Pipeline: `sounddevice` stream (16 kHz mono) → ring buffer → wake word → VAD-gated recording → STT.

- **Wake word:** openWakeWord runs on 80 ms frames on CPU. A detection above threshold opens a listening window.
- **VAD:** an energy-based detector written from scratch (rolling noise floor, hysteresis, minimum speech length, end-of-speech after \~700 ms of silence). It can later be swapped for Silero VAD.
- **STT:** faster-whisper or whisper.cpp on the GPU. The recorded utterance is transcribed in one pass, with an initial prompt containing the owner’s vocabulary (names, project terms) to improve accuracy.
- **Modes:** wake word (default), push-to-talk (hotkey), muted.

### 4.5 Voice Output

- **Sentence chunker:** consumes the LLM token stream and emits a sentence as soon as terminal punctuation appears.
- **TTS:** Piper synthesises each sentence on CPU into a PCM buffer.
- **Playback queue:** audio plays in order while later sentences synthesise, so speech starts before generation finishes.
- **Barge-in (P2):** while speaking, the mic stays active; detected speech flushes the queue and returns to listening. Echo is handled by headphones initially, with echo cancellation as a later step.

### 4.6 Persona Layer

The persona lives in `persona.md`: Raul’s name, how he addresses the owner, tone rules (concise, polished, dryly witty, never sycophantic), and behavioural rules (confirm before risky actions, admit uncertainty, keep spoken answers short). Dynamic context (date, time, location of the machine, recent notes) is added per turn. Optionally, a LoRA fine-tune on a small hand-written dialogue set can strengthen the style later (M5).

**Profile service *(v0.2, FR-52)*:** `persona.md` stays the persona source. A small versioned store adds structured preferences (key-value, readable by every subsystem) with rollback. Persona has no path to the permission engine: no persona or preference value can relax a permission rule.

### 4.7 Zones and Egress Gateway *(v0.2, FR-39, FR-45, FR-46)*

| Zone | Contents | Network | Enforced by |
| --- | --- | --- | --- |
| Vault | memory.db, profile, secrets, audit log | None | Encrypted store; owner-only permissions; no network namespace route |
| Core | `raul-core`, `raul-llm`, `raul-ears`, `raul-voice`, `raul-index` | No route to the internet | Network namespace, nftables default-deny |
| Web | `raul-collect`, `raul-web` | Allow-listed destinations only | Separate OS user, namespace, per-destination nftables rules |

The web zone cannot read the vault, the home directory, credentials or hardware sensors (thermal, frequency and power interfaces), because unprivileged sensor readings can reveal activity. Data moves one way: `raul-collect` writes text and metadata to a spool directory that `raul-index` reads. Nothing flows back except **egress-catalog** items.

**Egress catalog.** The gateway is allowlist-only and the default catalog is empty. A field may be added only if it is purpose-bound to a named receiver; coarse (minimum resolution, for example hourly aggregates); free of identifiers and stable fingerprints such as exact software versions; low-cardinality; and **jointly tested** with every other catalog item. System status such as CPU temperature stays local.

### 4.8 Knowledge Pipeline *(v0.2, FR-26 to FR-37)*

```
Source registry -> URL frontier -> Fetcher -> RAW STORE (immutable, zstd)   [web zone]
   -> spool -> Extract -> SCOPE GATE -> Dedup -> Domain classify             [core zone]
   -> Structure-aware chunk -> Indexes (BM25 + vector)
   -> Quality gate -> Promote snapshot -> kb_search
                          \-> quarantine (not indexed)
```

- **Control:** a systemd user service with start, pause and stop; checkpointed idempotent jobs; retries with backoff; a dead-letter queue. Jobs run only on AC power and when idle (systemd supports an AC-power condition; verify exact options on 26.04).
- **Source registry:** declarative config per source (adapter, license, cadence, rate limit, trust weight). Bulk dumps first, official APIs second, targeted crawling of allowlisted domains last. The owner checks each source’s terms; this is not legal advice.
- **Fetcher:** respects robots.txt, identifies itself, rate-limits per domain, and uses conditional requests. Raw bytes, headers, fetch time and license are stored content-addressed.
- **Extract:** HTML-to-text and PDF-to-structured-text with a per-document confidence score. PDFs with equations, tables or two-column layouts are the weakest point and are measured from day one.
- **Scope gate (FR-30):** cheap signals (source type, dated URL paths, bylines), then a small classifier trained with hard negatives such as popular-science articles. Ambiguous items go to quarantine and are never indexed.
- **Dedup (FR-31):** exact hashing plus near-duplicate detection (MinHash/LSH).
- **Classification (FR-32):** a fixed hierarchical multi-label taxonomy seeded from an existing scheme, with source-level priors and confidence scores. Low-confidence items stay searchable as “unclassified”.
- **Chunking and indexes:** structure-aware chunks that preserve equations, tables, code blocks and captions. BM25 (SQLite FTS5 or Tantivy as candidates) plus vectors (FAISS or a SQLite vector extension as candidates). The embedding model version is stored on every vector so a model change can trigger a re-embed from the raw store.
- **Quality gate (FR-34):** each batch builds a new snapshot and runs the retrieval eval and anomaly checks (extraction failure rate, duplicate rate, classifier confidence distribution). Promote on pass; on failure keep serving the old snapshot and log the reason.
- **Lifecycle (FR-35):** per-domain refresh cadence, `superseded_by` links, retraction flags, purge-by-source for takedowns.
- **Data-independent traffic (FR-37):** the collector’s schedule, destinations and request sizes come from the registry alone, so an observer learns nothing about the owner’s interests.

### 4.9 Retrieval and `kb_search` *(v0.2, FR-33, FR-38)*

`kb_search(query, domain=None, date_range=None)` is a `safe`-tier tool. It runs BM25 and vector search, merges and reranks the results, and returns a list of passages with source, license, fetch date and domain labels, or an explicit `no_match`. Passages are inserted into the prompt as delimited data. When the result is `no_match` and the question is a domain question, Raul says it has no source for the answer and does not answer from model weights.

### 4.10 Web Zone Tools *(v0.2, FR-40 to FR-44)*

Off by default; enabling is an explicit owner action and each use is logged. Level 1: search, fetch, extract text. Level 2: scripted browser recipes for known sites. Level 3: an open-ended browsing agent, built last, with lower expected success on a small model. The browser runs in a throwaway profile with no logins. All returned content is untrusted data: it can only come back as text and can never trigger a tool or change a permission. On-demand lookups reveal intent, so if they are enabled later they go through a VPN or anonymising layer.

### 4.11 Local System Extensions *(v0.2, FR-51 to FR-55)*

- **System status (FR-51):** read-only tools for CPU, RAM, disk, GPU, services and temperatures; values stay local.
- **Undo journal (FR-53):** file operations are scoped to configured roots, journaled, and reversible; deletes go to trash.
- **Proactivity (FR-54, P2):** event triggers with an interruption budget; defaults to at most 2 unsolicited interruptions per day and can be muted.
- **Workshop (FR-55, P2):** sandboxed code execution and analysis, exposed through the same tool registry and permission tiers.

### 4.12 Traceability *(v0.2)*

| Design element | Requirements |
| --- | --- |
| Orchestrator, router, tool registry | FR-1 to FR-10 |
| Memory system | FR-11 to FR-15, FR-47 |
| Audio and voice | FR-16 to FR-21, FR-24 |
| Services and config | FR-22, FR-23, FR-25, FR-49 |
| Zones, egress gateway | FR-39, FR-45, FR-46, FR-48, FR-50 |
| Knowledge pipeline, `kb_search` | FR-26 to FR-38 |
| Web zone tools | FR-40 to FR-44 |
| Local extensions, profile service | FR-51 to FR-55 |

## 5. Models

| Role | Choice | Notes |
| --- | --- | --- |
| LLM | Qwen3 8B or Llama 3.1 8B, GGUF Q4\_K\_M | Verify the latest 7–9B instruct model with tool support at build time. *(v0.2)* Also benchmark hybrid attention/state-space models in the 4–9B class (for example the Qwen3.5 9B class and Nemotron 3 Nano 4B): they keep the KV cache small, which helps at long context. Decide on this project’s own evals, not leaderboards |
| STT | faster-whisper `small` or `distil-medium` | English-first; larger models if VRAM allows |
| TTS | Piper, one British male voice | Fast on CPU; evaluate alternatives later |
| Wake word | openWakeWord, custom “Hey Raul” | Synthetic-data training is supported by the project |
| Embeddings | MiniLM-class sentence-transformers | CPU only. *(v0.2)* Also used for the knowledge index; a multilingual model if non-English domains are added |
| Scope gate and domain classifier *(v0.2)* | Small fine-tuned classifier | CPU; an LLM may label training data offline |
| Reranker *(v0.2)* | Small cross-encoder | CPU; applied to the top candidates only |

## 6. Configuration and Layout

```
raul/
  config.toml          # models, thresholds, paths, permissions, zones, egress catalog
  persona.md           # system prompt
  sources.toml         # (v0.2) knowledge source registry
  raul/
    core/              # orchestrator, agent loop, prompt builder, router
    tools/             # one file per tool group (incl. status, kb_search)
    memory/            # store, embeddings, retrieval, extraction
    audio/             # capture, vad, wakeword, stt
    voice/             # chunker, tts, playback
    safety/            # permissions, path guards, logging, undo journal
    knowledge/         # (v0.2) registry, extract, scope, dedup, classify,
                       #        chunk, index, retrieval, promote
    collect/           # (v0.2) web-zone fetcher and scheduler
    web/               # (v0.2) optional on-demand web tools
    privacy/           # (v0.2) egress gateway, zone setup, vault keys,
                       #        canaries, inference test
    profile/           # (v0.2) preferences store with rollback
    cli.py             # chat, memory, kb, doctor commands
  data/raul.db         # SQLite database (encrypted)
  data/raw/            # (v0.2) content-addressed raw store
  data/index/          # (v0.2) index snapshots
  logs/
  tests/
```

## 7. Security and Privacy

- No outbound network connections in normal operation; optionally enforced with a firewall rule for the Raul user. *(v0.2: required for the core zone, FR-45.)*
- Microphone audio is processed in memory and discarded; saved only in explicit debug mode.
- The database and logs live in the owner’s home directory with `0700` permissions; optional disk-level encryption. *(v0.2: encryption at rest is required, FR-47.)*
- The model never receives raw shell access. Each capability is an explicit, reviewed function.
- Confirmation prompts show the exact action and arguments before approval.
- An emergency **mute / stop** hotkey halts listening, speaking and any running tool.

### 7.1 Privacy standard *(v0.2)*

Only **negligible** data may leave the machine: data that gives an adversary no useful information about the owner **even when all released data, past and future, is combined and analysed**. Negligibility is tested, not assumed. Research has shown that even low-resolution CPU frequency and temperature readings can reveal user activity when sampled locally at fine resolution. A coarse, delayed figure sent off the machine is much weaker, but this is why the standard is a tested property and not a label.

### 7.2 Threat model *(v0.2)*

| Threat | In scope | Main defence |
| --- | --- | --- |
| AI providers and cloud services | Yes | No remote model calls at all |
| Websites and networks contacted | Yes | Data-independent traffic; anonymisation for any on-demand mode |
| Malware on the machine | Yes | Zones, minimal software, pinned dependencies |
| Prompt injection | Yes | Untrusted-data rule, web-zone isolation, tiers enforced in code |
| Physical theft | Yes | Full-disk encryption, hardware-bound keys |
| Other people in the room | Yes | Second factor for sensitive actions |
| Supply chain | Yes | Pinned versions and hashes, offline model verification |

### 7.3 Controls *(v0.2)*

- Full-disk encryption plus separately keyed vault, indexes and logs. Keys are bound to the TPM or a hardware key (candidate: systemd-cryptenroll; verify on 26.04).
- nftables default-deny; the core namespace has no route to the internet; DNS under local control for visibility.
- No accounts, telemetry or cloud logins in the core. Every dependency is run with the network blocked to check for phone-home behaviour.
- Models are downloaded once, checksum-verified against the publisher, and loaded only from safe tensor formats; pickle-style formats are avoided because they can run code at load time (confirm for the chosen loader).
- Dependencies pinned to versions and hashes; containers, if used, run with read-only filesystems and dropped privileges.
- A second factor (hardware key, PIN or paired device) gates `sensitive` actions; voice is convenience only (FR-48).
- Logs are encrypted, local and short-lived. They record tool calls and data flows without storing full private content.

### 7.4 Residual leaks *(v0.2)*

These cannot be engineered away: the ISP sees that the machine contacts certain servers and roughly how much data moves; IP address and timing reveal that RAUL exists and when the machine is online; and resistance to inference can only be tested against attacks we can think of. The 30-day adversarial inference test (section 9) measures resistance to the attacks we can build.

## 8. Error Handling and Observability

| Failure | Response |
| --- | --- |
| LLM server down | Raul says so, systemd restarts it, requests queue briefly |
| Malformed tool call | One corrective retry, then plain-text fallback |
| STT returns empty or low-confidence text | Raul asks the owner to repeat |
| GPU out of memory | Fall back to CPU Whisper or a smaller context; log the event |
| Tool exception | Error summarised to the model; Raul explains it in plain language |
| Collector crash, reboot or suspend *(v0.2)* | Checkpointed jobs resume; repeated failures go to a dead-letter queue |
| Extraction fails or has low confidence *(v0.2)* | Item logged and quarantined, never indexed |
| New snapshot fails the quality gate *(v0.2)* | Old snapshot keeps serving; reason logged and shown by `raul doctor` |
| Disk nearly full *(v0.2)* | Collection pauses; Raul warns the owner |
| Zone or egress violation attempt *(v0.2)* | Blocked by the firewall, logged, alert raised |
| `kb_search` returns no match *(v0.2)* | “I don’t know” answer (FR-38) |

Structured JSON logs record every turn, retrieval, tool call and latency per stage. A `raul doctor` command checks drivers, models, audio devices and services. *(v0.2)* It also checks zone isolation, firewall rules, snapshot status and collection health.

## 9. Testing Strategy

- **Unit tests:** tool-call parser, permission engine, path guard, memory ranking, sentence chunker, VAD on recorded fixtures. *(v0.2)* Also the scope gate, dedup, classifier thresholds, egress-catalog validator and snapshot promotion logic.
- **Evaluation sets:** 50 tool-use prompts (success rate), 30 memory-recall prompts, 20 wake-word and noise recordings. *(v0.2)* Also a per-domain expert-level retrieval Q&A set, at least 30 unanswerable questions, and a hand-labelled gold set for the classifier and scope gate.
- **Latency benchmarks:** per-stage timing for wake word → STT → first token → first audio. *(v0.2)* Also `kb_search` latency, and interactive latency while collection runs.
- **Safety tests:** injected instructions in notes, files and web pages must not trigger tools; confirm-tier tools never run without approval. *(v0.2)* Sensitive actions fail on voice alone.
- **Privacy tests *(v0.2)*:** packet capture (core zone shows zero outbound traffic over 7 days; web zone contacts only allowlisted hosts); canary secrets planted in the vault must never appear elsewhere; every dependency runs with the network blocked; and the **30-day adversarial inference test**, which trains classifiers on everything that left the machine to infer schedule, presence and activity. Any result better than chance means the catalog is not negligible and must shrink.
- **Resilience *(v0.2)*:** kill power and suspend mid-job; every job must resume.

## 10. Implementation Plan

| Phase | Work | Deliverable |
| --- | --- | --- |
| **M0** | NVIDIA driver, CUDA 12.8+, build llama.cpp, benchmark an 8B model. *(v0.2)* Plus the M0 checklist below | `llama-server` at ≥ 25 tok/s; hardware facts recorded |
| **M1** | Persona, agent loop with grammar-constrained tool calls, registry, 4+ tools, config, logging | Terminal Raul that can act |
| **M2** | SQLite schema, embeddings, retrieval, extraction, memory CLI | Persistent personal memory |
| **M3** | Capture, VAD, Whisper, sentence chunker, Piper, playback | Push-to-talk voice conversation |
| **M4** | openWakeWord, hotkeys, systemd user services, `raul doctor` | Hands-free “Hey Raul” |
| **M5** | File search, Home Assistant, calendar, barge-in, optional LoRA | Chosen expansions |
| **M6** *(v0.2)* | Zones, default-deny firewall, egress gateway, encryption at rest, second factor, verification harness (FR-39, FR-45 to FR-50) | Core zone shows zero outbound traffic for 7 days; vault canaries never escape |
| **M7** *(v0.2)* | Knowledge pipeline and `kb_search` for one first domain (FR-26 to FR-38) | 7-day unattended run; retrieval and grounding targets met |
| **M8** *(v0.2)* | Web-zone tools, status tools, profile service, proactivity, Workshop (FR-40 to FR-44, FR-51 to FR-55) | Injection suite passes; interruption budget respected |

M6 precedes M7 so the collector never fetches anything before the zones and egress rules exist.

**M0 checklist *(v0.2)***

1. Confirm RAM population and speed (`dmidecode`) and decide the 32 GB upgrade.
2. Confirm disk type and encryption state; enable full-disk encryption if absent.
3. Install the NVIDIA driver on Ubuntu 26.04 and confirm CUDA inference on the RTX 5050 (`nvidia-smi` plus a test build of llama.cpp).
4. Test the desktop on the iGPU with the RTX compute-only, and record free VRAM.
5. Confirm the real GPU power limit and sustained thermals under load.
6. Check whether the NPU is usable on Linux; treat it as optional.
7. Prototype zone isolation (users, namespaces, nftables) and verify with packet capture.

## 11. Learning Track (optional, in parallel)

To understand the neural parts, alongside the build: follow Karpathy’s *Let’s build GPT* and nanoGPT to write a tiny transformer; read llama.cpp’s inference code; study Whisper’s published architecture. These are for understanding and do not block any milestone.

## 12. Open Design Decisions

1. Final LLM choice after benchmarking tool-call reliability on the target GPU.
2. Unix sockets versus a lightweight local message bus between processes.
3. Whether Whisper stays on the GPU or moves to CPU if VRAM gets tight.
4. Echo cancellation approach for barge-in on laptop speakers.
5. Encryption at rest for memory. *(Resolved in v0.2: required, FR-47. Remaining choice is SQLCipher versus an encrypted volume.)*
6. *(v0.2)* Orchestrator class: dense 8B versus a hybrid 4–9B model, decided by M0 and M1 benchmarks including multi-needle long-context recall.
7. *(v0.2)* Isolation mechanism per zone (separate users and namespaces, containers, or VMs), given the RAM budget.
8. *(v0.2)* Vector index engine and reranker on CPU.
9. *(v0.2)* On-demand internet: stay collect-only, or add an anonymised mode.
10. *(v0.2)* Second-factor mechanism for sensitive actions.

## 13. Changes to v0.1 *(v0.2)*

| Item | v0.1 | v0.2 |
| --- | --- | --- |
| Process model | Four processes | Same four, plus `raul-index`, `raul-collect` and optional `raul-web`, grouped into zones |
| Tool tiers | safe / confirm / blocked | Unchanged; adds a `sensitive` flag (second factor) and an undo journal |
| Memory | SQLite, optional encryption | SQLite stays; encryption required; knowledge index kept separate |
| Network | None in normal operation | None in the core zone; only the opt-in web zone reaches the internet |
| RAM plan | \~2 GB core | Core plus knowledge services; 32 GB recommended |
| Milestones | M0–M5 | Same, with M6–M8 added and an extended M0 |
