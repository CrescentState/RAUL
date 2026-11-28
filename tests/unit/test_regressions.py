"""Reproductions for the 2026-11-21 codebase audit."""

import json
import threading
from pathlib import Path

import httpx
import pytest

from raul.config import ConfigError, LLMConfig, load_config
from raul.core.llm import LLMClient, LLMError
from raul.safety.permissions import Tier
from raul.tools import notes, system, timers
from raul.tools.registry import ToolError, ToolRegistry


def test_legacy_browser_closer_is_blocked():
    registry = ToolRegistry()
    spec = registry.register(system.close_browser)
    assert spec.tier is Tier.BLOCKED
    assert not registry.catalog()
    with pytest.raises(ToolError, match="disabled"):
        system.close_browser("all")


def test_browser_aliases_do_not_cross_browsers(monkeypatch, tmp_path):
    system.configure({"browser": "com.brave.Browser.desktop"})
    with pytest.raises(ToolError, match="not in the allowed"):
        system.open_app("chrome")
    system.configure({"browser": "google-chrome.desktop"})
    with pytest.raises(ToolError, match="not in the allowed"):
        system.open_app("brave")
    monkeypatch.setattr(system, "resolve_desktop_file", lambda _: tmp_path / "chrome.desktop")
    calls = []
    monkeypatch.setattr(system.shutil, "which", lambda _: "/usr/bin/google-chrome")
    monkeypatch.setattr(
        system, "_launch_browser", lambda name, binary: calls.append((name, binary))
    )
    system.open_app("chrome")
    assert calls == [("chrome", Path("/usr/bin/google-chrome"))]


@pytest.mark.parametrize("raw", ["profile", "~/raul-profile"])
def test_profile_is_resolved_from_config(monkeypatch, tmp_path, raw):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    config_file = config_dir / "config.toml"
    config_file.write_text(f'[tools.system]\nbrowser_profile_dir = "{raw}"\n')
    monkeypatch.chdir(tmp_path)
    expected = Path(raw).expanduser() if raw.startswith("~") else config_dir / raw
    assert load_config(config_file).tools.system.browser_profile_dir == expected


def test_directory_failure_is_config_error(tmp_path):
    (tmp_path / "data").write_text("not a directory")
    config = tmp_path / "config.toml"
    config.write_text("")
    with pytest.raises(ConfigError, match="directories"):
        load_config(config)


def test_notes_symlink_escape_does_not_read_or_modify_outside(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("secret")
    notes.configure(tmp_path / "notes")
    (tmp_path / "notes/notes.md").symlink_to(outside)
    registry = ToolRegistry()
    registry.register_all([notes.read, notes.append])
    for name, args in [("notes.read", {}), ("notes.append", {"text": "overwrite"})]:
        with pytest.raises(ToolError, match="outside allowed"):
            registry.call(name, args)
    assert outside.read_text() == "secret"


def test_cancelled_timer_callback_is_silent(capsys):
    timer_id = timers.set_timer(60).split()[1]
    timers.cancel(timer_id)
    timers._fire(timer_id, "cancelled")
    assert not capsys.readouterr().out


def test_timer_rejects_thread_timeout_overflow():
    before = timers.list_timers()
    with pytest.raises(ValueError, match="at most"):
        timers.set_timer(int(threading.TIMEOUT_MAX) + 1)
    assert timers.list_timers() == before


@pytest.mark.parametrize(
    "payload",
    [
        b"not-json",
        b"[]",
        b'{"choices":[{"message":null}]}',
        b'{"choices":[{"message":{"content":42}}]}',
    ],
)
def test_malformed_decision_becomes_llm_error(payload):
    with LLMClient(LLMConfig()) as llm:
        llm._client.close()
        llm._client = httpx.Client(
            base_url="http://model",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=payload)),
        )
        with pytest.raises(LLMError):
            llm.decide([])


@pytest.mark.parametrize(
    "payload",
    [
        "not-json",
        "[]",
        '{"error":"server failed"}',
        '{"choices":{}}',
        '{"choices":[null]}',
        '{"choices":[{"delta":{"content":42}}]}',
    ],
)
def test_malformed_stream_becomes_llm_error(payload):
    with LLMClient(LLMConfig()) as llm:
        llm._client.close()
        llm._client = httpx.Client(
            base_url="http://model",
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, text=f"data: {payload}\n\n")
            ),
        )
        with pytest.raises(LLMError):
            list(llm.stream_text([]))


def test_valid_model_protocol():
    action = json.dumps({"action": "answer", "tool": "", "args": {}})

    def handle(request):
        if json.loads(request.content).get("stream"):
            return httpx.Response(
                200,
                text=(
                    'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n'
                    'data: {"choices":[],"usage":{}}\n\ndata: [DONE]\n\n'
                ),
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": action}}]})

    with LLMClient(LLMConfig()) as llm:
        llm._client.close()
        llm._client = httpx.Client(base_url="http://model", transport=httpx.MockTransport(handle))
        assert llm.decide([]).action == "answer"
        assert llm.complete_text([]) == "Hello"


def test_notes_write_failure_is_tool_error(monkeypatch, tmp_path):
    notes.configure(tmp_path)
    (tmp_path / "notes.md").mkdir()
    registry = ToolRegistry()
    registry.register(notes.append)
    with pytest.raises(ToolError, match="notes.append failed"):
        registry.call("notes.append", {"text": "new note"})


def test_interrupted_stream_is_llm_error():
    class BrokenStream(httpx.SyncByteStream):
        def __iter__(self):
            yield b'data: {"choices":[{"delta":{"content":"Partial"}}]}\n\n'
            raise httpx.ReadError("disconnected")

    with LLMClient(LLMConfig()) as llm:
        llm._client.close()
        llm._client = httpx.Client(
            base_url="http://model",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=BrokenStream())),
        )
        chunks = llm.stream_text([])
        assert next(chunks) == "Partial"
        with pytest.raises(LLMError, match="disconnected"):
            next(chunks)


def test_timer_fires_once(capsys):
    timer_id = timers.set_timer(60, "tea").split()[1]
    with timers._lock:
        handle = timers._timers[timer_id]["handle"]
    handle.cancel()
    timers._fire(timer_id, "tea")
    timers._fire(timer_id, "tea")
    assert capsys.readouterr().out.count("tea finished") == 1
