# RAUL – Product Requirements Document (PRD)

*Version 0.1 · Draft · 20 November 2026 · Owner: Project lead (solo builder)*

## 1. Overview

**RAUL** is a personal, fully local AI butler that runs on the owner's own laptop. It listens for a wake word, understands spoken or typed requests, remembers the owner's preferences and history, uses tools to act on the computer, and replies in a polished, dryly witty butler voice. Everything runs offline by default: no cloud API is required for core functionality.

### 1.1 Vision

A private, extensible assistant the owner fully understands and controls, where every layer of the stack (audio, agent loop, memory, tools) is either hand-written or built from small, readable open-source components.

### 1.2 Why build it

- **Privacy:** voice, memory and files never leave the machine.
- **Ownership:** no subscriptions, rate limits or vendor changes.
- **Learning:** building each layer teaches how modern assistants actually work.
- **Personalisation:** RAUL's behaviour, tone and abilities are shaped entirely around one person.

## 2. Goals and Non-Goals

### 2.1 Goals

- G1. Run entirely on-device on the target hardware with no internet dependency for core features.
- G2. Hands-free voice interaction via a wake word ("Hey Raul").
- G3. Persistent, personal memory that improves responses over time.
- G4. A simple, extensible tool system so new abilities are one Python function away.
- G5. A consistent butler persona (polished, concise, lightly witty).
- G6. Safe by default: confirmation required before irreversible or sensitive actions.

### 2.2 Non-Goals (v1)

- Training a foundation LLM from scratch (open-weight models are used for the neural parts).
- Multi-user support or voice-based user identification.
- Mobile app, web UI or cloud sync.
- Vision / camera understanding.
- Fully autonomous long-running agents that act without the owner present.

## 3. Target User and Context

**Primary user:** the owner, a technically capable individual comfortable with Python and Linux.

**Target hardware:** Lenovo Legion 5 15AHP10; AMD Ryzen 7 260 (8 cores / 16 threads); 16 GB RAM; NVIDIA RTX 5050 Laptop GPU (8 GB VRAM); 1 TB SSD.

**Target OS:** Ubuntu 26.04 LTS, GNOME 50, Wayland, PipeWire audio.

## 4. User Stories

| ID | As the owner, I want to… | So that… |
| --- | --- | --- |
| U1 | say "Hey Raul" and speak a request | I can use it hands-free |
| U2 | type to Raul in a terminal | I can use it silently or when debugging |
| U3 | ask what time it is, set timers and reminders | I handle small daily tasks quickly |
| U4 | tell Raul facts about me and have them remembered | I don't repeat myself |
| U5 | ask "what did I say about X last week?" | I can recall past conversations |
| U6 | have Raul open apps, search files and adjust volume/brightness | I can control my computer by voice |
| U7 | be asked for confirmation before risky actions | nothing destructive happens by accident |
| U8 | add a new tool by writing one function | I can extend Raul easily |
| U9 | interrupt Raul while it is speaking | conversation feels natural |
| U10 | inspect and edit everything Raul remembers | I stay in control of my data |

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
| FR-13 | Automatic extraction of "worth remembering" facts after each session | P1 |
| FR-14 | Memory viewer/editor CLI: list, search, edit, delete, export | P1 |
| FR-15 | Memory decay / deduplication so storage stays relevant | P2 |

### 5.4 Voice

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-16 | Microphone capture with voice activity detection (VAD) | P1 |
| FR-17 | Speech-to-text using a local Whisper-family model | P1 |
| FR-18 | Wake word detection ("Hey Raul") running continuously on CPU | P1 |
| FR-19 | Text-to-speech using a local engine (Piper), speaking sentence-by-sentence while the LLM streams | P1 |
| FR-20 | Barge-in: speaking over Raul stops playback and starts listening | P2 |
| FR-21 | Custom wake word model trained on owner's voice | P2 |

### 5.5 System and Operations

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-22 | Single command to start all services; auto-start on login via systemd user service | P1 |
| FR-23 | Structured logging of every tool call and decision | P0 |
| FR-24 | Push-to-talk and mute controls (hotkey) | P1 |
| FR-25 | Config via a single YAML/TOML file | P0 |

## 6. Non-Functional Requirements

| Category | Requirement |
| --- | --- |
| **Latency** | Wake word to first spoken audio ≤ 2.5 s typical for short answers; text first-token ≤ 1 s |
| **Throughput** | LLM generation ≥ 25 tokens/s on the RTX 5050 |
| **Resources** | Total VRAM ≤ 7.5 GB; idle RAM ≤ 3 GB; idle CPU ≤ 10% |
| **Privacy** | No network calls in core operation; microphone audio never written to disk unless debug mode is enabled |
| **Reliability** | Each service (LLM, STT, TTS, wake word) restarts independently on crash |
| **Safety** | No tool executes a *confirm*-tier action without explicit approval; shell access is never given to the model unrestricted |
| **Maintainability** | Core modules readable in one sitting; each under \~500 lines; unit tests for parser, memory and permissions |
| **Portability** | Linux first; dependencies pinned and documented |

## 7. Success Metrics

- **Daily use:** owner uses Raul at least 5 times a day for two consecutive weeks.
- **Tool success rate:** ≥ 90% of tool calls parse and execute correctly on a 50-request test set.
- **Wake word:** ≤ 1 false activation per hour, ≥ 95% detection in a quiet room.
- **Memory:** recalls a stated fact correctly in ≥ 90% of 30 recall tests.
- **Zero unintended destructive actions** during the test period.

## 8. Milestones

| Milestone | Scope | Exit criteria |
| --- | --- | --- |
| **M0 – Foundations** | Verify NVIDIA driver/CUDA; build llama.cpp; run an 8B Q4 model | `llama-server` responds on localhost at ≥ 25 tok/s |
| **M1 – Text Raul (MVP)** | Persona, agent loop, tool registry, 4+ tools, logging, config | Can chat, call tools, and take notes from the terminal |
| **M2 – Memory** | SQLite store, embeddings, retrieval, memory CLI | Recalls facts across restarts |
| **M3 – Ears and Voice** | VAD, Whisper STT, Piper TTS, streaming speech | Spoken round trip works via push-to-talk |
| **M4 – Hands-free** | Wake word, barge-in (optional), systemd service | Starts at login, responds to "Hey Raul" |
| **M5 – Expansion** | File search, Home Assistant, calendar, LoRA persona tuning | Optional features chosen by owner |

## 9. Risks and Mitigations

| Risk | Likelihood | Mitigation |
| --- | --- | --- |
| 8B model is unreliable at structured tool calls | Medium | Constrained JSON output via llama.cpp grammars; few-shot examples; retry on parse failure |
| VRAM exhaustion with LLM + Whisper loaded | Medium | Smaller Whisper variant; run Whisper on CPU if needed; limit context to 8k |
| RTX 50-series driver/CUDA issues on Ubuntu | Medium | Validate in M0 before anything else; keep CPU fallback build |
| High voice latency | Medium | Stream LLM → TTS by sentence; keep models resident in memory; smaller models for simple intents |
| Wake word false triggers | Medium | Tunable threshold; require VAD confirmation; push-to-talk fallback |
| Prompt injection via file contents or notes | Medium | Treat tool output as untrusted data; permission tiers; no unrestricted shell |
| Scope creep | High | Strict milestone gating; P2 items deferred |
| Wayland restrictions on global hotkeys / app control | Low–Medium | Use GNOME-supported mechanisms (D-Bus, `gsettings`, desktop entries) |

## 10. Dependencies

- **Open-weight LLM:** 7–9B instruct model with tool-calling ability (e.g. Qwen3 8B or Llama 3.1 8B, GGUF Q4\_K\_M).
- **Inference:** llama.cpp (CUDA build).
- **STT:** whisper.cpp or faster-whisper.
- **TTS:** Piper.
- **Wake word:** openWakeWord.
- **Embeddings:** sentence-transformers (small model, CPU).
- **Storage:** SQLite.
- **Audio:** PipeWire via `sounddevice`.

## 11. Open Questions

1. How should Raul address the owner ("sir", first name, other)?
2. Which voice (Piper model) best fits the Raul persona?
3. Which smart-home or calendar systems, if any, need integration in M5?
4. Should memory be encrypted at rest?
5. Is an always-on mode (running on a separate small device later) desired?

## 12. Out of Scope for v1 (Parking Lot)

- Multi-room / multi-device audio
- Vision and screen understanding
- Email sending and any financial actions
- Cloud model fallback (could be added later as an explicit opt-in)
