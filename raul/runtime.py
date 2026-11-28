"""One synchronous session, owned by the calling thread in either terminal UI."""

import json
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass

from .browser.bridge import BrowserBridge, pairing_token
from .core.agent import Agent, AgentResult
from .core.llm import LLMClient, LLMError
from .core.responses import tool_response
from .memory.archive import ConversationArchive
from .memory.unlock import unlock_archive
from .safety.audit import AuditLog
from .safety.permissions import PermissionManager
from .tools import browser, browser_launch, build_registry, timers


@dataclass
class Session:
    agent: Agent
    bridge: BrowserBridge
    registry: object

    def command(self, text, *, cancel_event=None):
        command = text.strip()
        if command == "/reset":
            self.agent.reset()
            return AgentResult(
                "Active conversation context cleared. Archived history was retained."
            )
        if command in {"/profiles", "/browsers", "/tools"}:
            kind = {"/profiles": "profiles", "/browsers": "browsers", "/tools": "tools"}[command]
            data = self.inspect(kind)
            if kind == "tools":
                text = "\n".join(f"{row['name']}: {row['description']}" for row in data["tools"])
            else:
                name = "browser.profiles" if kind == "profiles" else "browser.list"
                text = tool_response(name, json.dumps(data))
            return AgentResult(text)
        return self.agent.respond(text, cancel_event=cancel_event)

    def inspect(self, kind):
        if kind == "profiles":
            return json.loads(browser_launch.profiles())
        if kind == "browsers":
            return json.loads(browser.list_tabs())
        if kind == "tools":
            return {"tools": self.registry.catalog()}
        raise ValueError("Unknown explorer view")


@contextmanager
def open_session(
    config,
    *,
    password,
    notify,
    on_text=None,
    on_tool=None,
    on_activity=None,
    confirm=None,
    unlock=None,
):
    if not config.persona_file.is_file():
        raise ValueError(f"Persona file not found: {config.persona_file}")
    audit = AuditLog(config.paths.log_dir / "audit.jsonl")
    with ExitStack() as stack:
        archive = stack.enter_context(
            ConversationArchive(config.paths.data_dir / "conversation-archive.sqlite3", audit=audit)
        )
        notify("status", {"archive": "Unlocking", "model": "Connecting", "browser": "Starting"})
        if unlock:
            unlock(archive)
        else:
            unlock_archive(
                archive,
                passphrase=lambda: password("Archive passphrase"),
                confirmation=lambda: password("Confirm archive passphrase"),
                notify=lambda text: notify("notice", text),
            )
        notify("status", {"archive": "Unlocked"})
        registry = build_registry(config, archive)
        timers.configure(lambda text: notify("timer", text))
        stack.callback(timers.configure, None)
        client = stack.enter_context(LLMClient(config.llm))
        if not client.health():
            raise LLMError(
                f"Local model is unreachable at {config.llm.base_url}. "
                "Start llama-server, then retry."
            )
        notify("status", {"model": "Ready"})
        bridge = BrowserBridge(pairing_token(config.paths.data_dir / "browser-token"))
        bridge.start()
        stack.callback(bridge.close)
        browser.configure(bridge)
        stack.callback(browser.configure, None)
        notify("status", {"browser": "Bridge ready"})
        agent = Agent(
            config,
            client,
            registry,
            PermissionManager(confirm),
            audit=audit,
            archive=archive,
            on_text=on_text,
            on_tool=on_tool,
            on_activity=on_activity,
        )
        yield Session(agent, bridge, registry)
