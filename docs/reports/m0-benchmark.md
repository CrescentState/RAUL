# M0 — Environment & Model Benchmark

*Recorded: 20 November 2026*

## Environment

| Item | Value |
| --- | --- |
| OS | Ubuntu 26.04.1 LTS (resolute), GNOME 50, Wayland, PipeWire 1.6.2 |
| GPU | NVIDIA GeForce RTX 5050 Laptop, 8151 MiB, driver 595.99.02 |
| CUDA toolkit | 13.5 (`/usr/local/cuda`) |
| llama.cpp | build 12588, commit `184862801` |
| Build | `GGML_CUDA=ON`, `CMAKE_CUDA_ARCHITECTURES=120` |
| Python | 3.12.13 (uv-managed venv) |

## Candidates

| Model | File | Quant |
| --- | --- | --- |
| Qwen3-8B | `~/models/Qwen3-8B-Q4_K_M.gguf` | Q4_K_M |
| Llama-3.1-8B-Instruct | `~/models/Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf` | Q4_K_M |

Server flags for all runs:

```bash
llama-server -m <model> -ngl 99 -c 8192 --host 127.0.0.1 --port 8080 --jinja --no-webui
```

Qwen3 was run with `chat_template_kwargs: {"enable_thinking": false}` so it emits
answers/actions directly rather than long reasoning traces.

## Speed (informal wall-clock)

Single completion request, `max_tokens=200`, measured with `time curl` (includes
HTTP and prompt processing, so it understates raw generation speed).

| Model | Completion tokens | Wall time | ≈ tok/s | VRAM |
| --- | --- | --- | --- | --- |
| Qwen3-8B | 200 (hit cap) | 3.10 s | ~64 | 5840 MiB |
| Llama-3.1-8B | 121 (stopped early) | 1.86 s | ~65 | 5672 MiB |

Both comfortably exceed the ≥25 tok/s target and stay under the 7.5 GB VRAM budget.

## Structured tool-call evaluation

Method: 10 prompts covering clock, timer, note append/read, volume, brightness,
app launch (tool calls) and two chat-only prompts (answers). Each turn was sent
with a constrained `response_format: json_schema` requiring:

```json
{"action": "tool" | "answer", "tool": "<name or empty>", "args": {}}
```

Metrics: valid JSON, correct action/tool selection, decision latency, VRAM.

| Model | Valid JSON | Correct action | Mean latency | VRAM peak |
| --- | --- | --- | --- | --- |
| **Qwen3-8B** | **10/10** | **10/10** | 0.52 s | 5846 MiB |
| Llama-3.1-8B | 10/10 | 7/10 | 0.37 s | 5680 MiB |

Llama's failures were all false "answer" decisions where a tool was expected:
`clock.now`, `notes.read`, and `system.open_app`. Llama was slightly faster per
decision, but Qwen3's reliability is the deciding factor for the agent loop.

Raw results: `/tmp/opencode/tool_eval_results.json`.

## Decision

**Locked model: Qwen3-8B (Q4_K_M), thinking disabled.**

Rationale: perfect structured tool selection on the starter tool set while
remaining well inside the speed and VRAM targets. Llama-3.1-8B is kept as a
fallback and can be selected by changing `llm.model_path` in `config.toml`.

Implications for the codebase:

- Send `chat_template_kwargs: {"enable_thinking": false}` for Qwen3 requests.
- Keep the LLM behind a client interface so the model can be swapped.
- Tool-call decisions use JSON-schema constrained decoding.

## Caveats

- Speed numbers are wall-clock and not directly comparable (Qwen3 hit the token
  cap; Llama stopped early). For precise throughput use llama-server
  `timings.predicted_per_second` or `--metrics`.
- Structured evaluation used the planned tool catalog, not the final registry;
  re-run `tests/eval` once the registry exists.
