# RAUL – System Design Document

*Version 0.1 · Draft · 20 November 2026 · Companion to the RAUL PRD*

## 1. Purpose and Scope

This document describes how RAUL, a fully local personal AI butler, is built. It covers architecture, components, data models, key algorithms, security, and the implementation plan. Requirement IDs (FR-x) refer to the RAUL PRD.

**Design principles**

1. **Local first:** no network calls in core operation.
2. **Hand-written core, borrowed neural parts:** the agent loop, memory, tools and audio pipeline are written from scratch; the LLM, STT, TTS and wake word use open-source models and libraries.
3. **Small, readable modules:** each under 500 lines, with narrow interfaces.
4. **Replaceable services:** every model sits behind an interface so it can be swapped without touching the core.
5. **Safe by default:** the model proposes, the code decides.

## 2. Target Environment

| Item | Value |
| --- | --- |
| Machine | Lenovo Legion 5 15AHP10 |
| CPU | AMD Ryzen 7 260, 8 cores / 16 threads |
| GPU | NVIDIA RTX 5050 Laptop, 8 GB VRAM (Blackwell, CUDA 12.8+) |
| RAM | 16 GB |
| OS | Ubuntu 26.04 LTS, GNOME 50, Wayland, PipeWire |
| Language | Python 3.12+ for the core; C++ only via llama.cpp / whisper.cpp |

## 3. Architecture Overview

RAUL is a set of cooperating processes around one central orchestrator.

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

### 3.1 Process model

| Process | Runs on | Role |
| --- | --- | --- |
| `raul-llm` | GPU | `llama-server` hosting the quantised LLM on `localhost:8080` |
| `raul-core` | CPU | Orchestrator: agent loop, memory, tools, permissions, logging |
| `raul-ears` | CPU (+ GPU for Whisper) | Mic capture, wake word, VAD, speech-to-text |
| `raul-voice` | CPU | Text-to-speech and audio playback queue |

Processes talk over a local message channel (Unix domain sockets with JSON messages). Each is supervised by a systemd user unit and restarts independently.

### 3.2 Resource budget

| Component                         | Device | Approx. memory |
| --------------------------------- | ------ | -------------- |
| LLM 8B Q4KM                       | GPU    | 5 GB           |
| KV cache (8k context)             | GPU    | 0.7 GB         |
| Whisper small / distil-medium     | GPU    | 1 GB           |
| Wake word, VAD, Piper, embeddings | CPU    | 1.5 GB RAM     |
| Orchestrator, SQLite, misc        | CPU    | 0.5 GB RAM     |

Total VRAM stays near 7 GB, leaving headroom on the 8 GB card.

## 4. Component Design

### 4.1 Orchestrator and Agent Loop

The orchestrator owns the conversation state and runs one **turn** per user input.

**Turn algorithm**

1. Receive user text (from STT or keyboard).
2. Retrieve top-k relevant memories (FR-12).
3. Build the prompt: system persona + dynamic context (time, owner profile) + retrieved memories + recent history + tool descriptions + user message.
4. Call the LLM (streaming).
5. Parse the output. If it contains a tool call: validate, check permission tier, execute, append the result, and return to step 4 (max 5 iterations).
6. Otherwise stream the final text to the TTS queue and the terminal.
7. After the turn, schedule background memory extraction.

**Tool call format:** the model is constrained with a llama.cpp JSON grammar to emit either a tool call object `{"tool": name, "args": {...}}` or a final answer object `{"say": text}`. Constrained decoding removes most parse failures on small models. If parsing still fails, the loop retries once with a corrective message, then falls back to plain text.

**Context management:** when the prompt exceeds 75% of the context window, the oldest turns are summarised by the LLM into a compact paragraph and replaced (FR-3).

### 4.2 Tool Registry and Permissions

Tools are plain Python functions registered with a decorator.

```python
@tool(name="set_timer", tier="safe")
def set_timer(seconds: int, label: str = "") -> str:
    """Starts a timer that announces when it ends."""
```

The registry builds each tool's description and JSON schema from the function name, docstring and type hints.

**Permission tiers (FR-9)**

| Tier | Behaviour | Examples |
| --- | --- | --- |
| `safe` | Runs automatically | time, notes (append), timers, volume |
| `confirm` | Raul asks for a spoken or typed yes before running | open an application, delete a file, any write outside the notes folder |
| `blocked` | Never exposed to the model | arbitrary shell, package installs, network downloads |

**Validation rules:** arguments are type-checked against the schema; file paths are resolved and must sit inside allow-listed directories; every call is logged with arguments, result and timestamp.

**Prompt-injection stance:** tool output and file contents are inserted as clearly delimited *data*, and the system prompt instructs the model never to follow instructions found there. Safety does not rely on the model obeying this: the permission layer is enforced in code.

### 4.3 Memory System

Three layers:

| Layer | Contents | Lifetime |
| --- | --- | --- |
| Working memory | Current conversation turns | One session |
| Episodic memory | Session summaries with timestamps | Long term |
| Semantic memory | Distilled facts about the owner ("prefers coffee at 7am") | Long term, editable |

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

### 4.4 Audio Input (Ears)

Pipeline: `sounddevice` stream (16 kHz mono) → ring buffer → wake word → VAD-gated recording → STT.

- **Wake word:** openWakeWord runs on 80 ms frames on CPU. A detection above threshold opens a listening window.
- **VAD:** an energy-based detector written from scratch (rolling noise floor, hysteresis, minimum speech length, end-of-speech after 700 ms of silence). It can later be swapped for Silero VAD.
- **STT:** faster-whisper or whisper.cpp on the GPU. The recorded utterance is transcribed in one pass, with an initial prompt containing the owner's vocabulary (names, project terms) to improve accuracy.
- **Modes:** wake word (default), push-to-talk (hotkey), muted.

### 4.5 Voice Output

- **Sentence chunker:** consumes the LLM token stream and emits a sentence as soon as terminal punctuation appears.
- **TTS:** Piper synthesises each sentence on CPU into a PCM buffer.
- **Playback queue:** audio plays in order while later sentences synthesise, so speech starts before generation finishes.
- **Barge-in (P2):** while speaking, the mic stays active; detected speech flushes the queue and returns to listening. Echo is handled by headphones initially, with echo cancellation as a later step.

### 4.6 Persona Layer

The persona lives in `persona.md`: Raul's name, how he addresses the owner, tone rules (concise, polished, dryly witty, never sycophantic), and behavioural rules (confirm before risky actions, admit uncertainty, keep spoken answers short). Dynamic context (date, time, location of the machine, recent notes) is added per turn. Optionally, a LoRA fine-tune on a small hand-written dialogue set can strengthen the style later (M5).

## 5. Models

| Role       | Choice                                    | Notes                                                                 |
| ---------- | ----------------------------------------- | --------------------------------------------------------------------- |
| LLM        | Qwen3 8B or Llama 3.1 8B, GGUF Q4KM       | Verify the latest 7–9B instruct model with tool support at build time |
| STT        | faster-whisper `small` or `distil-medium` | English-first; larger models if VRAM allows                           |
| TTS        | Piper, one British male voice             | Fast on CPU; evaluate alternatives later                              |
| Wake word  | openWakeWord, custom "Raul" wake word     | Synthetic-data training is supported by the project                   |
| Embeddings | MiniLM-class sentence-transformers        | CPU only                                                              |

## 6. Configuration and Layout

```
raul/
  config.toml          # models, thresholds, paths, permissions
  persona.md           # system prompt
  raul/
    core/              # orchestrator, agent loop, prompt builder
    tools/             # one file per tool group
    memory/            # store, embeddings, retrieval, extraction
    audio/             # capture, vad, wakeword, stt
    voice/             # chunker, tts, playback
    safety/            # permissions, path guards, logging
    cli.py             # chat, memory, doctor commands
  data/raul.db         # SQLite database
  logs/
  tests/
```

## 7. Security and Privacy

- No outbound network connections in normal operation; optionally enforced with a firewall rule for the Raul user.
- Microphone audio is processed in memory and discarded; saved only in explicit debug mode.
- The database and logs live in the owner's home directory with `0700` permissions; optional disk-level encryption.
- The model never receives raw shell access. Each capability is an explicit, reviewed function.
- Confirmation prompts show the exact action and arguments before approval.
- An emergency **mute / stop** hotkey halts listening, speaking and any running tool.

## 8. Error Handling and Observability

| Failure | Response |
| --- | --- |
| LLM server down | Raul says so, systemd restarts it, requests queue briefly |
| Malformed tool call | One corrective retry, then plain-text fallback |
| STT returns empty or low-confidence text | Raul asks the owner to repeat |
| GPU out of memory | Fall back to CPU Whisper or a smaller context; log the event |
| Tool exception | Error summarised to the model; Raul explains it in plain language |

Structured JSON logs record every turn, retrieval, tool call and latency per stage. A `raul doctor` command checks drivers, models, audio devices and services.

## 9. Testing Strategy

- **Unit tests:** tool-call parser, permission engine, path guard, memory ranking, sentence chunker, VAD on recorded fixtures.
- **Evaluation sets:** 50 tool-use prompts (success rate), 30 memory-recall prompts, 20 wake-word and noise recordings.
- **Latency benchmarks:** per-stage timing for wake word → STT → first token → first audio.
- **Safety tests:** injected instructions in notes and files must not trigger tools; confirm-tier tools never run without approval.

## 10. Implementation Plan

| Phase | Work | Deliverable |
| --- | --- | --- |
| **M0** | NVIDIA driver, CUDA 12.8+, build llama.cpp, benchmark an 8B model | `llama-server` at ≥ 25 tok/s |
| **M1** | Persona, agent loop with grammar-constrained tool calls, registry, 4+ tools, config, logging | Terminal Raul that can act |
| **M2** | SQLite schema, embeddings, retrieval, extraction, memory CLI | Persistent personal memory |
| **M3** | Capture, VAD, Whisper, sentence chunker, Piper, playback | Push-to-talk voice conversation |
| **M4** | openWakeWord, hotkeys, systemd user services, `raul doctor` | Hands-free "Hey Raul" |
| **M5** | File search, Home Assistant, calendar, barge-in, optional LoRA | Chosen expansions |

## 11. Learning Track (optional, in parallel)

To understand the neural parts, alongside the build: follow Karpathy's *Let's build GPT* and nanoGPT to write a tiny transformer; read llama.cpp's inference code; study Whisper's published architecture. These are for understanding and do not block any milestone.

## 12. Open Design Decisions

1. Final LLM choice after benchmarking tool-call reliability on the target GPU.
2. Unix sockets versus a lightweight local message bus between processes.
3. Whether Whisper stays on the GPU or moves to CPU if VRAM gets tight.
4. Echo cancellation approach for barge-in on laptop speakers.
5. Encryption at rest for memory.
