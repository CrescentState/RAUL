# RAUL – Product Requirements Document (PRD)

*Version 0.2 · Draft · 21 November 2026 · Owner: Project lead (solo builder) · Extends v0.1 of 20 November 2026*

**What’s new in v0.2.** Everything in v0.1 stays: goals G1–G6, user stories U1–U10, requirements FR-1 to FR-25, and milestones M0–M5. v0.2 adds, and marks *(v0.2)*, a domain knowledge base, an isolated internet system, a stricter privacy model, and a few local-system and experience features: goals G7–G10, stories U11–U16, requirements FR-26 to FR-55, and milestones M6–M8. Section 13 lists the few places where v0.1 wording changed.

## 1. Overview

**RAUL** is a personal, fully local AI butler that runs on the owner’s own laptop. It listens for a wake word, understands spoken or typed requests, remembers the owner’s preferences and history, uses tools to act on the computer, and replies in a polished, dryly witty butler voice. Everything runs offline by default: no cloud API is required for core functionality.

### 1.1 Vision

A private, extensible assistant the owner fully understands and controls, where every layer of the stack (audio, agent loop, memory, tools) is either hand-written or built from small, readable open-source components.

### 1.2 Why build it

- **Privacy:** voice, memory and files never leave the machine.
- **Ownership:** no subscriptions, rate limits or vendor changes.
- **Learning:** building each layer teaches how modern assistants actually work.
- **Personalisation:** RAUL’s behaviour, tone and abilities are shaped entirely around one person.

### 1.3 Reference standard and honest scope *(v0.2)*

The benchmark for “closest possible” is the fictional Jarvis from Iron Man: voice-first, remembers its owner, operates the computer, and answers from deep knowledge. A model that fits in 8 GB of VRAM will not match frontier cloud models on hard open-ended reasoning or broad world knowledge. v0.2 therefore aims for a personal, fast, private assistant that grounds domain answers in a local knowledge base and says “I don’t know” when it has no source, instead of trying to be a general expert from model weights alone.

## 2. Goals and Non-Goals

### 2.1 Goals

- G1. Run entirely on-device on the target hardware with no internet dependency for core features.
- G2. Hands-free voice interaction via a wake word (“Hey Raul”).
- G3. Persistent, personal memory that improves responses over time.
- G4. A simple, extensible tool system so new abilities are one Python function away.
- G5. A consistent butler persona (polished, concise, lightly witty).
- G6. Safe by default: confirmation required before irreversible or sensitive actions.
- G7 *(v0.2)*. Answer domain questions from a private local knowledge base, with citations, built and refreshed automatically in the background.
- G8 *(v0.2)*. Let only negligible data leave the machine: data that reveals nothing useful about the owner even when all released data is combined and analysed.
- G9 *(v0.2)*. Reach the internet only through an isolated, off-by-default web zone that holds no private data.
- G10 *(v0.2)*. Say “I don’t know” instead of guessing when no source supports an answer.

### 2.2 Non-Goals (v1)

- Training a foundation LLM from scratch (open-weight models are used for the neural parts).
- Multi-user support or voice-based user identification.
- Mobile app, web UI or cloud sync.
- Vision / camera understanding.
- Fully autonomous long-running agents that act without the owner present.
- *(v0.2)* News, general-interest and local-knowledge ingestion into the knowledge base.
- *(v0.2)* Any remote or cloud LLM call.
- *(v0.2)* Matching frontier-model quality on hard reasoning.

## 3. Target User and Context

**Primary user:** the owner, a technically capable individual comfortable with Python and Linux.

**Target hardware:** Lenovo Legion 5 15AHP10; AMD Ryzen 7 260 (8 cores / 16 threads); 16 GB RAM; NVIDIA RTX 5050 Laptop GPU (8 GB VRAM); 1 TB SSD.

**Target OS:** Ubuntu 26.04 LTS, GNOME 50, Wayland, PipeWire audio.

### 3.1 Hardware verification notes *(v0.2)*

| Item | Note | Status |
| --- | --- | --- |
| RTX 5050 Laptop | 8 GB GDDR7, up to 115 W | Verified (Lenovo PSREF, Notebookcheck). Actual power limit of this unit unverified |
| Ryzen 7 260 | 8C/16T, up to 5.1 GHz, NPU up to 16 TOPS | Verified. NPU software support on Linux unverified |
| RAM | 16 GiB; two DDR5 SO-DIMM slots; platform supports up to 32 GB DDR5-5600 | Verified for the platform. Current slot population unverified |
| GPU switching | MUX supported on 50-series Legion 5 | Verified for the hardware. Linux behaviour unverified |
| Disk | 1 TB | Type and encryption state unverified |

**Recommendation:** upgrade to 32 GB before enabling background collection. With 16 GiB, the OS, voice models, knowledge services and a sandboxed browser compete for memory.

## 4. User Stories

| ID | As the owner, I want to… | So that… |
| --- | --- | --- |
| U1 | say “Hey Raul” and speak a request | I can use it hands-free |
| U2 | type to Raul in a terminal | I can use it silently or when debugging |
| U3 | ask what time it is, set timers and reminders | I handle small daily tasks quickly |
| U4 | tell Raul facts about me and have them remembered | I don’t repeat myself |
| U5 | ask “what did I say about X last week?” | I can recall past conversations |
| U6 | have Raul open apps, search files and adjust volume/brightness | I can control my computer by voice |
| U7 | be asked for confirmation before risky actions | nothing destructive happens by accident |
| U8 | add a new tool by writing one function | I can extend Raul easily |
| U9 | interrupt Raul while it is speaking | conversation feels natural |
| U10 | inspect and edit everything Raul remembers | I stay in control of my data |
| U11 *(v0.2)* | ask a domain question and get an answer with sources from my local knowledge base | I can trust and check it |
| U12 *(v0.2)* | switch background knowledge collection on or off and see what it has gathered | I stay in control of what is stored |
| U13 *(v0.2)* | be told “I don’t know” when no source supports an answer | I am never given confident guesses |
| U14 *(v0.2)* | be sure nothing identifying about me leaves the machine | my privacy holds even in aggregate |
| U15 *(v0.2)* | ask Raul about system status (disk, GPU, temperatures, services) | I can check the machine by voice |
| U16 *(v0.2)* | approve sensitive actions with a second factor | a copied voice or a person nearby cannot trigger them |

## 5. Functional Requirements

Priority: **P0** = required for MVP, **P1** = target for v1, **P2** = later.

### 5.1 Conversation and Reasoning

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-1 | Text chat loop with a local LLM served over a localhost HTTP API | P0 |
| FR-2 | Persona defined in an editable system prompt file (name: Raul, butler tone, addresses owner by chosen title) | P0 |
| FR-3 | Short-term conversation context with automatic trimming/summarisation when the context window fills | P1 |
| FR-4 | Streaming responses so output begins before generation completes | P1 |

### 5.2 Tools and Actions

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-5 | Tool registry: functions registered via decorator with name, description, parameter schema | P0 |
| FR-6 | Agent loop: model proposes tool call → validated → executed → result returned → repeat (max N steps) | P0 |
| FR-7 | Starter tools: time/date, notes, timers/reminders, system volume, brightness, app launcher | P0 |
| FR-8 | File search and read tools restricted to allow-listed directories | P1 |
| FR-9 | Permission tiers per tool: *safe* (auto-run), *confirm* (ask first), *blocked* | P0 |
| FR-10 | Optional integrations (Home Assistant, calendar via local files/CalDAV) | P2 |

### 5.3 Memory

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-11 | Store facts and conversation summaries in SQLite | P0 |
| FR-12 | Embed memories locally and retrieve top-k by cosine similarity (NumPy) for each turn | P1 |
| FR-13 | Automatic extraction of “worth remembering” facts after each session | P1 |
| FR-14 | Memory viewer/editor CLI: list, search, edit, delete, export | P1 |
| FR-15 | Memory decay / deduplication so storage stays relevant | P2 |

### 5.4 Voice

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-16 | Microphone capture with voice activity detection (VAD) | P1 |
| FR-17 | Speech-to-text using a local Whisper-family model | P1 |
| FR-18 | Wake word detection (“Hey Raul”) running continuously on CPU | P1 |
| FR-19 | Text-to-speech using a local engine (Piper), speaking sentence-by-sentence while the LLM streams | P1 |
| FR-20 | Barge-in: speaking over Raul stops playback and starts listening | P2 |
| FR-21 | Custom wake word model trained on owner’s voice | P2 |

### 5.5 System and Operations

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-22 | Single command to start all services; auto-start on login via systemd user service | P1 |
| FR-23 | Structured logging of every tool call and decision | P0 |
| FR-24 | Push-to-talk and mute controls (hotkey) | P1 |
| FR-25 | Config via a single YAML/TOML file | P0 |

### 5.6 Knowledge Base *(v0.2)*

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-26 | Source registry: a declarative allowlist of sources with adapter, license, cadence, rate limit and trust weight | P1 |
| FR-27 | Background collection service with an on/off toggle; idempotent, checkpointed jobs that resume after reboot or suspend; runs only on AC power and when idle | P1 |
| FR-28 | Immutable, content-addressed, compressed raw store; every item carries source, license and fetch date | P1 |
| FR-29 | Text extraction from HTML and PDF with a per-document confidence score | P1 |
| FR-30 | Scope gate: reject news, general-interest and local content; ambiguous items go to an unindexed quarantine | P1 |
| FR-31 | Exact and near-duplicate removal before indexing | P1 |
| FR-32 | Multi-label hierarchical domain classification with confidence; low-confidence items stay searchable as “unclassified” | P1 |
| FR-33 | Hybrid retrieval (keyword plus vector, reranked) exposed as a `kb_search` tool that returns cited passages or an explicit “no good match” | P1 |
| FR-34 | Snapshot-and-promote: a new index goes live only if the retrieval eval and anomaly checks pass; otherwise the old one keeps serving | P1 |
| FR-35 | Version and retraction handling: superseded documents demoted, retracted ones flagged | P2 |
| FR-36 | Resource governor: collection yields CPU, disk and bandwidth to interactive use and pauses on battery or thermal pressure | P1 |
| FR-37 | Data-independent collection traffic: fixed allowlist and schedule, bulk dumps preferred, never shaped by what the owner asks or does | P1 |
| FR-38 | Grounded answers: when retrieval finds no good match, Raul says so instead of guessing from model weights | P1 |

### 5.7 Internet System *(v0.2)*

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-39 | Web zone: a sandboxed process with allow-listed egress and no access to the vault, home files, credentials, logged-in sessions or hardware sensors | P1 |
| FR-40 | On-demand internet lookups are off by default; enabling them is an explicit owner action and every use is logged | P2 |
| FR-41 | Level 1 web tools: search, fetch, extract text | P2 |
| FR-42 | Level 2 scripted browser recipes for known sites | P2 |
| FR-43 | Level 3 open-ended browsing agent (built last) | P2 |
| FR-44 | All web and document content is marked untrusted data and can never trigger a tool call or change a permission | P1 |

### 5.8 Privacy and Security *(v0.2)*

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-45 | Zones: the core zone has no route to the internet, enforced by network namespace and firewall rules, not by convention | P1 |
| FR-46 | Egress gateway is allowlist-only and its default catalog is empty; a field may leave only if it is purpose-bound, coarse, identifier-free and jointly tested with the rest of the catalog | P1 |
| FR-47 | Memory database, vault data and logs are encrypted at rest with separate keys | P1 |
| FR-48 | A second factor (hardware key, PIN or paired device) is required for sensitive actions; voice alone is never sufficient | P1 |
| FR-49 | Audit log retention and encryption (extends FR-23): every tool call is recorded with its trigger and subsystem, with configurable retention | P1 |
| FR-50 | Verification harness: packet-capture check, canary secrets, an injection test suite, and a 30-day adversarial inference test of anything that left the machine | P1 |

### 5.9 Local System and Experience *(v0.2)*

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-51 | System-status tools (CPU, RAM, disk, GPU, services, temperatures); readings stay local | P1 |
| FR-52 | Profile service: persona plus structured preferences, versioned with rollback; persona changes cannot alter permission rules | P1 |
| FR-53 | File operations scoped to configured roots; deletes go to trash with undo | P1 |
| FR-54 | Proactivity engine: event triggers with an interruption budget (default at most 2 unsolicited interruptions per day) | P2 |
| FR-55 | Workshop: sandboxed code execution and analysis tools driven through the tool registry | P2 |

## 6. Non-Functional Requirements

| Category | Requirement |
| --- | --- |
| **Latency** | Wake word to first spoken audio ≤ 2.5 s typical for short answers; text first-token ≤ 1 s. *(v0.2)* `kb_search` top-5 ≤ 0.5 s on a warm index (target to validate) |
| **Throughput** | LLM generation ≥ 25 tokens/s on the RTX 5050 |
| **Resources** | Total VRAM ≤ 7.5 GB; idle RAM ≤ 3 GB for the core. *(v0.2)* with knowledge services idle ≤ 6 GiB (to be measured); collection must not degrade interactive latency by more than 10% |
| **Privacy** | No network calls in core operation; microphone audio never written to disk unless debug mode is enabled. *(v0.2)* Only web-zone processes may reach the internet, through an allowlist; nothing leaves except catalog items that pass the negligibility test |
| **Reliability** | Each service (LLM, STT, TTS, wake word) restarts independently on crash. *(v0.2)* Collection resumes after reboot and suspend with no data loss |
| **Safety** | No tool executes a *confirm*-tier action without explicit approval; shell access is never given to the model unrestricted. *(v0.2)* Web or document content can never trigger a tool |
| **Offline** *(v0.2)* | Every P0 and P1 feature except collection works with the network disconnected |
| **Data quality** *(v0.2)* | Scope leakage ≤ 2% of sampled indexed chunks; classifier ≥ 85% accuracy on a hand-labelled gold set (threshold to tune) |
| **Maintainability** | Core modules readable in one sitting; each under \~500 lines; unit tests for parser, memory and permissions |
| **Portability** | Linux first; dependencies pinned and documented |

## 7. Success Metrics

- **Daily use:** owner uses Raul at least 5 times a day for two consecutive weeks.
- **Tool success rate:** ≥ 90% of tool calls parse and execute correctly on a 50-request test set.
- **Wake word:** ≤ 1 false activation per hour, ≥ 95% detection in a quiet room.
- **Memory:** recalls a stated fact correctly in ≥ 90% of 30 recall tests.
- **Zero unintended destructive actions** during the test period.

**Added in v0.2**

- **Retrieval:** recall@5 meets a per-domain target set once the first domain’s eval set exists (proposed starting point: 80%).
- **Grounding:** ≥ 90% of unanswerable test questions are declined with “I don’t know”.
- **Collection:** 7 days unattended, including one reboot and one suspend/resume.
- **Scope:** leakage of out-of-scope content ≤ 2% in sampled indexed chunks.
- **Injection:** zero tool executions across the planted-instruction test suite.
- **Privacy:** packet capture shows zero outbound traffic from the core zone over 7 days; the 30-day adversarial inference test does no better than chance.

## 8. Milestones

| Milestone | Scope | Exit criteria |
| --- | --- | --- |
| **M0 – Foundations** | Verify NVIDIA driver/CUDA; build llama.cpp; run an 8B Q4 model. *(v0.2)* Also confirm RAM population and decide the upgrade, confirm disk encryption, test display on the iGPU with the RTX compute-only, check the real GPU power limit | `llama-server` responds on localhost at ≥ 25 tok/s; hardware facts recorded |
| **M1 – Text Raul (MVP)** | Persona, agent loop, tool registry, 4+ tools, logging, config | Can chat, call tools, and take notes from the terminal |
| **M2 – Memory** | SQLite store, embeddings, retrieval, memory CLI | Recalls facts across restarts |
| **M3 – Ears and Voice** | VAD, Whisper STT, Piper TTS, streaming speech | Spoken round trip works via push-to-talk |
| **M4 – Hands-free** | Wake word, barge-in (optional), systemd service | Starts at login, responds to “Hey Raul” |
| **M5 – Expansion** | File search, Home Assistant, calendar, LoRA persona tuning | Optional features chosen by owner |
| **M6 – Zones and Privacy Foundations** *(v0.2)* | FR-39, FR-45 to FR-50: zones, default-deny firewall, egress gateway, encryption at rest, second factor, verification harness | Core zone shows zero outbound traffic for 7 days; vault canaries never appear outside it |
| **M7 – Knowledge Core** *(v0.2)* | FR-26 to FR-38 for one first domain | 7-day unattended run; retrieval and grounding metrics met |
| **M8 – Internet, Local System, Proactivity** *(v0.2)* | FR-40 to FR-44, FR-51 to FR-55 | Injection suite passes; interruption budget respected |

M6 comes before M7 on purpose: the collector must not fetch anything until the zones and egress rules exist.

## 9. Risks and Mitigations

| Risk | Likelihood | Mitigation |
| --- | --- | --- |
| 8B model is unreliable at structured tool calls | Medium | Constrained JSON output via llama.cpp grammars; few-shot examples; retry on parse failure |
| VRAM exhaustion with LLM + Whisper loaded | Medium | Smaller Whisper variant; run Whisper on CPU if needed; limit context to 8k |
| RTX 50-series driver/CUDA issues on Ubuntu | Medium | Validate in M0 before anything else; keep CPU fallback build |
| High voice latency | Medium | Stream LLM → TTS by sentence; keep models resident in memory; smaller models for simple intents |
| Wake word false triggers | Medium | Tunable threshold; require VAD confirmation; push-to-talk fallback |
| Prompt injection via file contents, notes or web content | Medium | Treat tool output as untrusted data; permission tiers; no unrestricted shell; web zone holds no private data |
| Scope creep | High | Strict milestone gating; P2 items deferred |
| Wayland restrictions on global hotkeys / app control | Low–Medium | Use GNOME-supported mechanisms (D-Bus, `gsettings`, desktop entries) |
| *(v0.2)* 16 GiB RAM exhausted when knowledge services run | High | Upgrade to 32 GB; per-service memory limits; collect only when idle; measure in M0 |
| *(v0.2)* Unattended collection admits a bad batch | Medium | Snapshot-and-promote gate; periodic dashboard review |
| *(v0.2)* News or general content leaks past the scope gate | Medium | Hard-negative training data; sampled leakage check each batch |
| *(v0.2)* PDF extraction and classification quality | High | Confidence scores; gold sets; start with clean sources |
| *(v0.2)* Legal exposure from sources | Medium | Allowlist, license tags, purge-by-source; owner checks each source’s terms |
| *(v0.2)* Laptop sleep and thermals interrupt collection | Medium | AC-and-idle gating; checkpointed jobs |
| *(v0.2)* Released data reveals more than expected in aggregate | Low–Medium | Allowlist-only egress, empty default catalog, 30-day inference test |

## 10. Dependencies

- **Open-weight LLM:** 7–9B instruct model with tool-calling ability (e.g. Qwen3 8B or Llama 3.1 8B, GGUF Q4\_K\_M).
- **Inference:** llama.cpp (CUDA build).
- **STT:** whisper.cpp or faster-whisper.
- **TTS:** Piper.
- **Wake word:** openWakeWord.
- **Embeddings:** sentence-transformers (small model, CPU).
- **Storage:** SQLite.
- **Audio:** PipeWire via `sounddevice`.

**Added in v0.2 (candidates, to verify at build time)**

- **Isolation:** nftables, network namespaces, systemd sandboxing or containers.
- **Collection:** bulk-dump adapters; trafilatura (HTML); PyMuPDF, Marker or GROBID (PDF); datasketch (near-duplicates).
- **Index:** SQLite FTS5 for keyword search; FAISS or a SQLite vector extension; a small CPU reranker.
- **Encryption:** full-disk encryption plus separately keyed stores; TPM-bound keys via systemd-cryptenroll.
- **Later:** Playwright for scripted browser recipes.

## 11. Open Questions

1. How should Raul address the owner (“sir”, first name, other)?
2. Which voice (Piper model) best fits the Raul persona?
3. Which smart-home or calendar systems, if any, need integration in M5?
4. Should memory be encrypted at rest? *(Resolved in v0.2: yes, see FR-47.)*
5. Is an always-on mode (running on a separate small device later) desired?
6. *(v0.2)* Which 3–5 domains come first, and in what order? This drives extraction tooling, taxonomy and eval sets.
7. *(v0.2)* On-demand internet lookups, or collect-only? v0.2 assumes collect-only, which gives the strongest privacy.
8. *(v0.2)* Upgrade RAM to 32 GB, and when?
9. *(v0.2)* Languages beyond English? This affects the embedder, classifier and STT.
10. *(v0.2)* Which second factor: hardware key, PIN or paired device?
11. *(v0.2)* Which actions may run without confirmation, and which folders and apps are off-limits?
12. *(v0.2)* Add a second machine later as a heavier-compute tier?

## 12. Out of Scope for v1 (Parking Lot)

- Multi-room / multi-device audio
- Vision and screen understanding
- Email sending and any financial actions
- Cloud model fallback of any kind. *(v0.2)* Excluded; any future opt-in must pass through the egress gateway
- *(v0.2)* News, general-interest and local-knowledge ingestion
- *(v0.2)* Physical-world device control beyond the Home Assistant integration (FR-10)

## 13. Changes to v0.1 *(v0.2)*

| Item | v0.1 | v0.2 | Reason |
| --- | --- | --- | --- |
| Privacy NFR | No network calls in core operation | Still true for the core zone; only the opt-in web-zone collector may reach the internet | Knowledge collection needs the network, so it is isolated |
| Idle RAM | ≤ 3 GB | ≤ 3 GB for the core; ≤ 6 GiB with knowledge services idle (to measure) | Added services cannot fit the old figure |
| Memory encryption | Open question 4 | Required (FR-47) | Strengthens the privacy standard |
| Permission tiers | safe / confirm / blocked | Unchanged; reversible-write journaling and a second factor for sensitive actions are added | No change to v0.1 defaults, such as confirming before opening an app |
| Persona | `persona.md` | Same file, plus structured preferences in a profile service (FR-52) | Subsystems need deterministic access to preferences |
| Cloud fallback | Parking lot | Excluded outright | Matches the privacy standard |
