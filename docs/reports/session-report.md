# RAUL Session Report

> Browser feature update, 2026-11-21: the debug-port closer described below is now
> blocked and replaced with paired extension inventory and confirmed close plans.
> See [browser control setup and current behavior](../guides/browser-control.md). Earlier
> browser findings and verification results below describe the historical audit.


Date: 2026-11-21 (session continuation)
Scope: Local AI butler (RAUL) — M0 benchmark, M1 implementation, live prompt suite, browser close/open fixes.

## Audit correction — 2026-11-21

See [the codebase audit and fixes](codebase-audit.md) for the current verified
status. The live-suite and browser-smoke statements below are historical, and
some contradict the unresolved issues listed later in this report. They do not
establish that the current browser code works on the desktop.

The audit corrected browser HTTP closing, cross-browser aliases, profile paths,
notes path enforcement, model-response errors, failed-turn logging, timer edge
cases, and configuration filesystem diagnostics. Browser close now requires an
explicit target ID or `all`; empty and friendly-name selections are rejected.
The retained argument name `window_id` identifies a discovered page target (tab),
not a desktop window. Automated checks pass; live desktop verification remains
outstanding. Earlier “default/friendly” close semantics below are superseded.

## Overview

RAUL is a fully local AI butler running on an Ubuntu 26.04.1 / GNOME Wayland / PipeWire host with an
NVIDIA RTX 5050 (8151 MiB) and a llama.cpp CUDA server serving Qwen3-8B Q4_K_M. The project reached the
M1 text MVP stage and was validated with a 40-prompt live suite against the local model.

## Environment

- OS: Ubuntu 26.04.1 (resolute)
- DE/Wayland: GNOME Wayland; PipeWire 1.6.2
- GPU: RTX 5050, 8151 MiB; driver 595.99.02; CUDA toolkit 13.5; llama.cpp build 12588 (commit 184862801);
  `GGML_CUDA=ON`, `CMAKE_CUDA_ARCHITECTURES=120`
- Python: 3.12.13 via uv
- Server: `llama-server -m <model> -ngl 99 -c 8192 --host 127.0.0.1 --port 8080 --jinja --no-webui`
- Models: `~/models/Qwen3-8B-Q4_K_M.gguf`, `~/models/Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf`

## Completed work

### Benchmark and decision

- M0 benchmark evaluated Qwen3-8B vs Meta-Llama-3.1-8B-Instruct.
- Qwen3-8B: 10/10 valid tool calls, mean 0.52s, 5846 MiB VRAM.
- Llama: 7/10 valid tool calls (10/10 valid JSON).
- Decision: use Qwen3-8B Q4_K_M.

### M1 implementation

- Created `raul/config.py`, `raul/cli.py`, `raul/core/*`, `raul/tools/*`, `raul/safety/*`, memory/audio/voice stubs.
- Added `config.toml`, `persona.md`, `README.md`, `docs/reports/m0-benchmark.md`, pyproject updates, tests.

### Fixes applied

- `ToolEvent.ok`; `system._run` raises `ToolError`.
- `open_app` uses `gio launch` and resolves desktop files.
- Brightness permission hint (video group / log out/in).
- CLI status ok/failed/denied.
- TOML fix: apps mapping moved to `[tools.system.apps]` subtable (inline table was invalid across lines).

### Live suite results

- Runner: `/tmp/opencode/run_suite.py` (later cleared from /tmp).
- Run 1: 34 PASS / 4 FAIL / 4 WARN.
- Fixes: answer token cap (400), persona/protocol hardening, notes-delete refusal, test isolation.
- Run 2 (after fixes): **38 PASS / 4 WARN / 0 FAIL**.

### Browser work (latest)

- Default browser set to Brave (`com.brave.Browser.desktop`); dedicated profile dir `data/runtime/brave-raul`.
- Brave binary candidates: `/opt/brave.com/brave/brave`, `/usr/bin/brave-browser-stable`.
- Launch adds `--remote-debugging-port=9222`.
- Close tool: `system.browser.close` (`window_id`).
  - hex window id → CDP close specific window.
  - `all` → CDP close all open windows.
  - default/friendly → CDP close (assistant-opened browser windows).
- Open aliases: `brave`/`google-chrome`/`chrome` → `browser` (Brave).
- Live smokes: Brave open→close success; Chrome open expected-fail (not allowlisted).

## What needs to be done next

- Resolve ongoing browser issues:
  - Open brave still not resolving.
  - Close browser not closing (now CDP-based; 404s seen).
  - Open chrome should open Chrome (not Brave).
- Final live verification of browser open/close flows.
- Commit pending changes.

## What is breaking / not working as intended

- Open brave: ongoing.
- Close browser: not closing (CDP close / 404).
- Open chrome: opened Brave, not Chrome.
- Close-all / close semantics per latest design.

## What is working correctly as intended

- M1 core tools/tests/lint/format.
- Brave launch/close basics (live-verified).
- Suite green post-fixes.
- Close tool paths (hex / all / default) unit-tested.

## Open questions / loose ends

- Whether `open chrome` should map to Chrome or Brave (user clarified: specific → Chrome).
- How to identify/close specific browser instances via CDP per browser.
- Screen-watching capability question (deferred).
