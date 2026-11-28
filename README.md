# RAUL

A fully local, private AI butler. Listens for "Hey Raul", understands spoken or
typed requests, remembers preferences, and uses tools to act on the computer —
everything runs on-device, with no cloud dependency for core operation.

See [the PRD](docs/design/product-requirements.md)
and [the System Design](docs/design/system-design.md).

## Status

Milestone **M1 (Text MVP)** has passed its reliability and privacy gate. Notes stay in the
owner's private local file (`data/notes/notes.md`) across restarts, and the local LLM server must
be loopback-only. Full persistent personal memory and voice remain future milestones. The model,
runtime, and environment are validated; see [the M0 benchmark](docs/reports/m0-benchmark.md).

## Requirements

- Ubuntu 26.04 LTS, GNOME/Wayland, PipeWire
- NVIDIA GPU (~8 GB VRAM), driver with CUDA 13.x support
- CUDA toolkit 13.5, `cmake`, `ninja`, `g++`
- Python 3.12 (managed by `uv`)
- llama.cpp built with `GGML_CUDA=ON`, `CMAKE_CUDA_ARCHITECTURES=120`
- Qwen3-8B GGUF (Q4_K_M), thinking disabled

## Quick start

```bash
# 1. Start the local LLM server (loopback only, explicit port)
~/src/llama.cpp/build/bin/llama-server \
  -m ~/models/Qwen3-8B-Q4_K_M.gguf \
  -ngl 99 -c 8192 --host 127.0.0.1 --port 8080 --jinja

# 2. Set up the project
uv sync --all-extras

# 3. Talk to Raul
uv run raul chat
```

The LLM server must be loopback-only. The `[llm] base_url` setting must be an `http` endpoint on
`localhost`, `127.0.0.1`, or `::1` with an explicit port; RAUL rejects remote hosts and insecure or
unexpected schemes with a configuration error at load time.

Notes taken through RAUL are stored in the private local file configured by
`[paths] notes_dir` (by default `data/notes/notes.md`) and remain there across restarts; they are
not moved into or imported from the encrypted conversation archive.

## Layout

```text
raul/
  browser/   browser transports, native/Guest helpers, installer, update server
  core/      agent loop, action protocol, LLM client, conversation history
  tools/     agent-facing tool registry and tool implementations
  safety/    permissions, path guards, audit logging
  memory/    future memory implementation (M2)
  audio/     future capture/STT implementation (M3)
  voice/     future speech implementation (M3)
browser-extension/  Chrome/Brave extension; path kept stable for installed browsers
tests/
  unit/      Python tests grouped into browser/, core/, safety/, and tools/
  extension/ JavaScript extension tests
  eval/      opt-in browser/desktop smoke tests
docs/
  design/    product requirements and system design
  guides/    current setup and usage
  plans/     implementation plans
  reports/   benchmarks, audits, session reports
config.toml  configuration
persona.md   editable assistant persona
```

See the [documentation index](docs/README.md) for setup, design, and reports.

The `raul/browser_*.py` launchers preserve paths used by existing native hosts,
services, and setup commands. New code belongs in `raul/browser/`.

## User and permission notes

- App-based tools launch through `gio`, so they need a full desktop session
  (session bus, `WAYLAND_DISPLAY`/`DISPLAY`) — a bare TTY/SSH shell will not work.
- Brightness writes go through sysfs backlight nodes and require the user to be
  in the `video` group; log out and back in after adding the user to the group.

Browser control uses an automatically installed local Chrome/Brave extension and
a Guest-only desktop accessibility helper. It lists window
and tab titles/URLs, prepares exact selections, and executes explicitly requested individual or bulk
closures, including manually opened ordinary and Guest windows; private windows are excluded.
Complete the one-time administrator setup, start chat, then
follow [browser setup and examples](docs/guides/browser-control.md). Named-profile
and Guest launches, `/profiles`, explicit alias mapping, and requested new-profile
creation are available; restart RAUL and load extension 0.2.2 for scoped follow-up tasks. The old debug-port
closer is disabled. Bare browser launches request a new default-profile window; named requests target the named profile.

See [the codebase audit](docs/reports/codebase-audit.md) for the earlier audit and
[browser feature plan](docs/plans/browser-control.md) for the implemented design.

## Terminal interface

`uv run raul chat` opens a full-screen conversation with a searchable explorer,
keyboard-selectable choices and task status. Use `uv run raul chat --plain` for
the scrolling interface. F1 opens help, Ctrl+P opens commands, F3 toggles the
explorer and Esc requests stopping after the current step. Restart an existing
chat to load these changes. See [terminal UI guide](docs/guides/terminal-ui.md).

## Testing

```bash
uv run pytest
uv run ruff check .
node --experimental-default-type=module tests/extension/control.test.mjs
```

Conversation archiving remembers its key in your desktop keyring after the first
passphrase unlock, with a passphrase fallback when the keyring is unavailable. See
[private history and compaction](docs/guides/conversation-history.md) and the
[stabilization checkpoint](docs/reports/m1-stabilization-checkpoint.md).

Notes stay in their private local file and survive restarts; the local LLM server
stays loopback-only. See the
[M1 reliability and privacy gate](docs/reports/m1-stabilization-checkpoint.md).
