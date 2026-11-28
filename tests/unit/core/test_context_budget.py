from __future__ import annotations

import json
from pathlib import Path

import httpx

from raul.config import RaulConfig
from raul.core.agent import Action, Agent
from raul.core.llm import LLMClient
from raul.safety.audit import AuditLog
from raul.safety.permissions import PermissionManager
from raul.tools.registry import ToolRegistry, tool


def _llm_client(handler) -> LLMClient:
    client = LLMClient.__new__(LLMClient)
    client.config = type(
        "C",
        (),
        {
            "context_size": 8192,
            "base_url": "http://model",
            "timeout_s": 5.0,
            "enable_thinking": False,
        },
    )()
    client._client = httpx.Client(base_url="http://model", transport=httpx.MockTransport(handler))
    return client


def _token_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/apply-template":
        assert "messages" in json.loads(request.content)
        return httpx.Response(200, json={"prompt": "rendered"})
    if request.url.path == "/tokenize":
        assert json.loads(request.content)["content"] == "rendered"
        return httpx.Response(200, json={"tokens": [1, 2, 3, 4]})
    if request.url.path == "/props":
        return httpx.Response(200, json={"default_generation_settings": {"n_ctx": 8192}})
    return httpx.Response(404, json={})


def test_llm_token_count_uses_rendered_prompt_and_tokenizer() -> None:
    llm = _llm_client(_token_handler)
    count = llm.token_count(
        [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "hello"},
        ]
    )
    assert count == 4
    assert llm.context_capacity() == 8192


def test_llm_context_capacity_falls_back_to_config() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/props":
            return httpx.Response(200, json={"n_ctx": 4096})
        return httpx.Response(404, json={})

    llm = _llm_client(handler)
    assert llm.context_capacity() == 4096


def test_context_budget_is_seventy_five_percent_of_effective_capacity() -> None:
    @tool("clock.now", description="now")
    def now() -> str:
        return "now"

    config = RaulConfig(persona_file=Path("/nonexistent"))
    config.llm.context_size = 8192
    llm = _llm_client(_token_handler)
    agent = Agent(config, llm, ToolRegistry(), PermissionManager(lambda *_: True))
    agent.registry.register(now)
    assert agent._context_budget() == 6144


class ScriptedLLM:
    def __init__(self) -> None:
        self.token_count_value = 10
        self.actions = [Action(action="tool", tool="clock.now", args={}), Action(action="answer")]

    def decide(self, messages):
        if self.actions:
            return self.actions.pop(0)
        return Action(action="answer")

    def stream_text(self, messages, *, temperature=None):
        yield "Done, Sir."

    def token_count(self, messages):
        return self.token_count_value

    def context_capacity(self):
        return 8192


def test_trim_history_drops_completed_turns_only(tmp_path) -> None:
    from raul.memory.archive import ConversationArchive

    archive = ConversationArchive(tmp_path / "archive.sqlite3")
    archive.setup("test")
    llm = ScriptedLLM()
    llm.token_count_value = 10**6
    config = RaulConfig(persona_file=Path("/nonexistent"))
    agent = Agent(
        config,
        llm,
        ToolRegistry(),
        PermissionManager(lambda *_: True),
        archive=archive,
        audit=AuditLog(Path("/tmp/raul-audit-budget.jsonl")),
    )
    for _ in range(3):
        agent.history.add_user("completed turn")
        agent.history.add_assistant("answer")
    agent._active_start = 6
    assert len(agent.history) == 6
    dropped = agent._trim_history(6144)
    assert dropped == 6
    assert len(agent.history) == 0
    assert agent._active_start == 0


def test_oversized_active_request_is_rejected_clearly() -> None:
    llm = ScriptedLLM()
    llm.token_count_value = 10**6
    config = RaulConfig(persona_file=Path("/nonexistent"))
    agent = Agent(
        config,
        llm,
        ToolRegistry(),
        PermissionManager(lambda *_: True),
        audit=AuditLog(Path("/tmp/raul-audit-budget2.jsonl")),
    )
    result = agent.respond("a very long oversized request that cannot fit")
    assert "context budget" in result.text
