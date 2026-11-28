"""The agent loop: decide, validate, execute, repeat, then answer."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from threading import Event
from typing import Any, Protocol

from ..config import RaulConfig
from ..memory.archive import ArchiveError, ConversationArchive
from ..safety.audit import AuditError, AuditLog
from ..safety.permissions import PermissionManager, Tier
from ..tools.registry import ToolClarification, ToolError, ToolRegistry, UnknownTool
from .actions import Action
from .history import History
from .llm import LLMError
from .prompt import action_system_prompt, answer_system_prompt
from .responses import tool_response
from .state import Clarification, TurnCancelled
from .tasks import RequestedTasks


class LLM(Protocol):
    def decide(self, messages: list[dict[str, Any]]) -> Action: ...

    def stream_text(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float | None = None,
    ) -> Iterator[str]: ...

    def token_count(self, messages: list[dict[str, Any]]) -> int: ...

    def context_capacity(self) -> int: ...


@dataclass
class ToolEvent:
    name: str
    args: dict[str, Any]
    approved: bool
    ok: bool
    result: str
    needs_choice: bool = False


@dataclass
class AgentResult:
    text: str
    tool_events: list[ToolEvent] = field(default_factory=list)
    iterations: int = 0
    clarification: Clarification | None = None
    status: str = "completed"


class Agent:
    def __init__(
        self,
        config: RaulConfig,
        llm: LLM,
        registry: ToolRegistry,
        permissions: PermissionManager,
        *,
        audit: AuditLog | None = None,
        on_text: Callable[[str], None] | None = None,
        on_tool: Callable[[ToolEvent], None] | None = None,
        archive: ConversationArchive | None = None,
        session_id: str | None = None,
        on_activity: Callable[[str, str], None] | None = None,
    ) -> None:
        self.config = config
        self.llm = llm
        self.registry = registry
        self.permissions = permissions
        self.audit = audit
        self.on_text = on_text
        self.on_tool = on_tool
        self.on_activity = on_activity
        self._cancel_event = None
        self._turn_events = []
        self.archive = archive
        self.session_id = session_id or uuid.uuid4().hex
        self.history = History()
        self._archive_failed = False
        self._history_used = False
        self._recall_requested = False
        self._fresh_plans = set()
        self._fresh_open_plans = set()
        self._launch_scope = None
        self.tasks = RequestedTasks(self)
        self._active_start: int = 0
        self.catalog = registry.catalog()
        if config.persona_file.is_file():
            self.persona = config.persona_file.read_text(encoding="utf-8")
        else:
            self.persona = (
                "You are Raul, a private local AI butler. "
                f"Address the owner as {config.owner.title}."
            )

    def reset(self) -> None:
        self.history.clear()
        self.tasks.pending = None

    def respond_choice(self, clarification_id: str, choice_id: str, *, cancel_event=None):
        pending = self.tasks.clarification()
        if pending and pending.id == clarification_id:
            for index, choice in enumerate(pending.choices, 1):
                if choice.id == choice_id:
                    return self.respond(str(index), cancel_event=cancel_event)
        return AgentResult(
            "That choice expired or was already used. Repeat the request.", status="failed"
        )

    def respond(self, user_text: str, *, cancel_event: Event | None = None) -> AgentResult:
        if not user_text.strip():
            return AgentResult(
                self.tasks._question(self.tasks.pending) if self.tasks.pending else "",
                clarification=self.tasks.clarification(),
                status="waiting" if self.tasks.pending else "completed",
            )
        if self._archive_failed:
            raise ArchiveError("Archive writes failed; restart and unlock before continuing")
        self._private_browser_requested = bool(
            re.search(
                r"\b(?:open|launch|close|list|show)\s+(?:(?:an?|the|all)\s+)?"
                r"(?:private|incognito)\b",
                user_text,
                re.I,
            )
        )
        self._browser_modifiers = bool(re.search(r"\b(profile|guest)\b", user_text, re.I))
        self._history_used = False
        self._replay_requested = bool(
            re.search(r"same way|as before|like last time", user_text, re.I)
        )
        self._recall_ambiguous = False
        self._partial_answer = ""
        self._fresh_plans = set()
        self._fresh_open_plans = set()
        self._launch_scope = None
        self._owner_request = user_text
        self._recall_requested = self._replay_requested or bool(
            re.search(
                r"\b(history|earlier|previous|before|past|remember|yesterday|ago)\b|same way",
                user_text,
                re.I,
            )
        )
        correlation_id = f"{self.session_id}:{uuid.uuid4()}"
        routing_source = "cli"
        self._correlation_id = correlation_id
        self._started = time.monotonic()
        self._cancel_event = cancel_event
        self._turn_events = []
        try:
            if self.on_activity:
                self.on_activity("working", "Processing request")
            if self.archive is not None:
                self.archive.compact_due()
            result = self._respond(
                user_text, correlation_id=correlation_id, routing_source=routing_source
            )
            if self.archive is not None:
                self.archive.commit_answer(self.session_id, result.text)
            if self.on_activity:
                self.on_activity(
                    result.status, "Choose an option" if result.clarification else "Ready"
                )
            return result
        except TurnCancelled:
            self.tasks.pending = None
            completed = [tool_response(e.name, e.result, ok=e.ok) for e in self._turn_events]
            message = "\n".join(
                [
                    *completed,
                    *(["Partial answer: " + self._partial_answer] if self._partial_answer else []),
                    "Stopped before the next step. Completed actions were not undone.",
                ]
            )
            self.history.add_assistant(message)
            try:
                if self.archive:
                    self.archive.commit_answer(self.session_id, message)
                self._audit_turn(
                    correlation_id=correlation_id,
                    routing_source="cli",
                    iterations=len(self._turn_events),
                    tools=[e.name for e in self._turn_events],
                    truncated=True,
                    outcome="cancelled",
                )
            except (ArchiveError, AuditError):
                self._archive_failed = True
                raise
            if self.on_text:
                self.on_text(message)
            return AgentResult(message, self._turn_events.copy(), status="cancelled")
        except (LLMError, ArchiveError, AuditError) as exc:
            message = (
                (f"Partial answer: {self._partial_answer}\n" if self._partial_answer else "")
                + "This turn was interrupted. Earlier tool results remain valid; "
                "do not repeat completed actions."
            )
            if isinstance(exc, (ArchiveError, AuditError)):
                self._archive_failed = True
            elif self.archive is not None:
                self.archive.commit_answer(self.session_id, message)
            if isinstance(exc, AuditError):
                self._archive_failed = True
            self.history.add_assistant(message)
            if self.audit is not None and not isinstance(exc, AuditError):
                self.audit.record_turn(
                    correlation_id=correlation_id,
                    routing_source=routing_source,
                    iterations=self.config.llm.max_tool_iterations,
                    tools=[],
                    truncated=True,
                    outcome="interrupted",
                    timing_ms=0.0,
                )
            raise

    def _respond(
        self,
        user_text: str,
        *,
        correlation_id: str = "default",
        routing_source: str = "cli",
    ) -> AgentResult:
        if self.archive is not None:
            self.archive.commit_user_request(self.session_id, user_text, turn_id=correlation_id)
        self._active_start = len(self.history)
        self.history.add_user(user_text)
        self._check_cancel()
        requested = self.tasks.run(user_text)
        if requested is not None:
            text, events = requested
            self.history.add_assistant(text)
            self._audit_turn(
                correlation_id=correlation_id,
                routing_source="deterministic",
                iterations=len(events),
                tools=[e.name for e in events],
                truncated=False,
                outcome="clarification"
                if self.tasks.pending
                else ("failed" if any(not e.ok for e in events) else "completed"),
            )
            if self.on_text:
                self.on_text(text)
            return AgentResult(
                text,
                events,
                len(events),
                self.tasks.clarification(),
                "waiting"
                if self.tasks.pending
                else (
                    "failed" if self.tasks.failed or any(not e.ok for e in events) else "completed"
                ),
            )
        events: list[ToolEvent] = []
        token_budget = self._context_budget()
        for iteration in range(1, self.config.llm.max_tool_iterations + 1):
            system_prompt = self._action_prompt()
            if self._prompt_token_count(system_prompt) > token_budget:
                self._trim_history(token_budget)
            if self._prompt_token_count(system_prompt) > token_budget:
                text = (
                    "The conversation exceeded the local context budget, so I stopped before "
                    "sending it to the model. The full result of the last tool is archived; I have "
                    "not repeated the tool. Sir, please ask a shorter or more specific question."
                )
                self.history.add_assistant(text)
                self._audit_turn(
                    correlation_id=correlation_id,
                    routing_source=routing_source,
                    iterations=iteration,
                    tools=[event.name for event in events],
                    truncated=True,
                    outcome="interrupted",
                )
                return AgentResult(text, events, iteration)
            self._check_cancel()
            action = self.llm.decide(self._messages(self._action_prompt()))
            self._check_cancel()
            if self.audit is not None:
                self.audit.record(
                    "decision",
                    correlation_id=correlation_id,
                    routing_source="model",
                    action=action.action,
                    tool=action.tool if action.tool in self.registry else "<unknown>",
                )
            if action.action == "answer":
                text = self._answer()
                self.history.add_assistant(text)
                self._audit_turn(
                    correlation_id=correlation_id,
                    routing_source=routing_source,
                    iterations=iteration,
                    tools=[event.name for event in events],
                    truncated=False,
                    outcome="completed",
                )
                return AgentResult(text, events, iteration)

            event = self._run_tool(action, correlation_id=correlation_id)
            events.append(event)
            self._publish_tool(event)
            self.history.add_tool_result(event.name, event.result)
            if (
                not event.approved
                or event.name
                in {"system.open_app", "browser.close", "browser.profile_alias", "browser.profiles"}
                or (event.name.startswith("browser.") and not event.ok)
            ):
                text = (
                    event.result
                    if re.search(r"\b(?:as|raw)\s+json\b|\bjson\s+format\b", user_text, re.I)
                    else tool_response(event.name, event.result, ok=event.ok)
                )
                self.history.add_assistant(text)
                self._audit_turn(
                    correlation_id=correlation_id,
                    routing_source=routing_source,
                    iterations=iteration,
                    tools=[event.name for event in events],
                    truncated=False,
                    outcome="completed"
                    if event.ok
                    else ("denied" if not event.approved else "failed"),
                )
                if self.on_text is not None:
                    self.on_text(text)
                return AgentResult(text, events, iteration)

        text = "I could not complete that within the allowed number of steps, Sir."
        self.history.add_assistant(text)
        self._audit_turn(
            correlation_id=correlation_id,
            routing_source=routing_source,
            iterations=self.config.llm.max_tool_iterations,
            tools=[event.name for event in events],
            truncated=True,
            outcome="interrupted",
        )
        return AgentResult(text, events, self.config.llm.max_tool_iterations)

    def _context_budget(self) -> int:
        effective = min(self.config.llm.context_size, self.llm.context_capacity())
        output_reserve = max(256, self.config.llm.max_answer_tokens) + 64
        budget = int(effective * 0.75)
        return max(1, min(budget, effective - output_reserve - 64))

    def _prompt_token_count(self, system_prompt: str) -> int:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            *self.history.messages(),
        ]
        return self.llm.token_count(messages)

    def _trim_history(self, token_budget: int, system_prompt: str | None = None) -> int:
        if self.archive is None:
            return 0
        dropped = 0
        while (
            self._active_start
            and self._prompt_token_count(system_prompt or self._action_prompt()) > token_budget
        ):
            count = self.history.drop_oldest_turn(self._active_start)
            if not count:
                break
            self._active_start -= count
            dropped += count
        if dropped and self.audit is not None:
            self.audit.record_archive_operation(
                correlation_id=getattr(self, "_correlation_id", "test"),
                operation="context_trim",
                outcome="completed",
            )
        return dropped

    def _action_prompt(self) -> str:
        return action_system_prompt(self.persona, self.config, self.catalog)

    def _messages(self, system_prompt: str) -> list[dict[str, Any]]:
        return [{"role": "system", "content": system_prompt}, *self.history.messages()]

    def _run_tool(
        self, action: Action, *, correlation_id: str = "default", requested: bool = False
    ) -> ToolEvent:
        self._check_cancel()
        self._clarification = None
        action_id = f"{correlation_id}:{uuid.uuid4().hex}"
        started = time.monotonic()
        if (
            not requested
            and self._launch_scope
            and action.tool in {"browser.list", "browser.prepare_close"}
        ):
            scope = self._launch_scope
            if action.args.get("browser", "").casefold() not in {"", scope["browser"]}:
                return ToolEvent(
                    action.tool, action.args, False, False, "Task must stay in the launched browser"
                )
            if action.args.get("profile", "").casefold() not in {
                "",
                scope["profile"].casefold(),
                scope.get("requested_profile", "").casefold(),
            }:
                return ToolEvent(
                    action.tool, action.args, False, False, "Task must stay in the launched profile"
                )
            action.args = {**action.args, "browser": scope["browser"], "profile": scope["profile"]}
            if scope.get("profile_id"):
                action.args["profile_id"] = scope["profile_id"]
        try:
            tool = self.registry.get(action.tool)
        except UnknownTool:
            result = f"Unknown tool: {action.tool}."
            self._audit_tool(
                correlation_id=action_id,
                tool="<unknown>",
                validation_status="unknown",
                permission_outcome="denied",
                execution_status="failed",
            )
            return ToolEvent(action.tool, action.args, False, False, result)

        try:
            tool.validate(action.args)
        except Exception as exc:
            result = f"Invalid arguments for {tool.name}: {exc}"
            self._audit_tool(
                correlation_id=action_id,
                tool=tool.name,
                validation_status="invalid",
                permission_outcome="not_evaluated",
                execution_status="failed",
            )
            return ToolEvent(tool.name, action.args, False, False, result)

        denial = ""
        if hasattr(self, "_owner_request") and tool.writes and not requested:
            denial = (
                "The action is not resolved from your explicit request. "
                "Please specify the action and target directly; no action was taken."
            )
        if (
            not requested
            and getattr(self, "_replay_requested", False)
            and not action.tool.startswith("history.")
            and (not self._history_used or getattr(self, "_recall_ambiguous", False))
        ):
            denial = "Recall and disambiguate the earlier workflow with the owner before acting."
        elif action.tool.startswith("history.") and not self._recall_requested:
            denial = "Historical recall requires an owner request."
        elif action.tool == "browser.close" and action.args.get("plan_id") not in self._fresh_plans:
            denial = "Prepare a fresh close plan in this turn."
        if (
            action.tool == "system.open_app"
            and not requested
            and getattr(self, "_browser_modifiers", False)
            and action.args.get("name", "").casefold()
            in {"brave", "chrome", "browser", "google-chrome"}
        ):
            denial = "Use browser.prepare_open; preserve the requested profile or Guest mode."
        if (
            action.tool == "browser.prepare_open"
            and not requested
            and getattr(self, "_browser_modifiers", False)
            and not action.args.get("profile")
            and not action.args.get("guest")
        ):
            denial = (
                "Keep the requested profile or Guest mode; do not substitute the default profile."
            )
        if (
            action.tool == "browser.open"
            and action.args.get("plan_id") not in self._fresh_open_plans
        ):
            denial = "Prepare a fresh launch plan in this turn."
        if getattr(self, "_private_browser_requested", False) and (
            action.tool.startswith("browser.") or action.tool == "system.open_app"
        ):
            denial = (
                "Private/incognito browser access is unsupported; no Guest/default substitution."
            )
        if denial:
            self._audit_tool(
                correlation_id=action_id,
                tool=tool.name,
                validation_status="valid",
                permission_outcome="denied",
                execution_status="denied",
                timing_ms=(time.monotonic() - started) * 1000,
            )
            return ToolEvent(action.tool, action.args, False, False, denial)
        approved = self.permissions.authorize(
            tool.name,
            Tier.CONFIRM
            if self._history_used and not tool.name.startswith("history.")
            else tool.tier,
            action.args,
            requested=(tool.name, action.args.copy()) if requested else None,
        )
        record_id = None
        if self.archive is not None:
            record_id = self.archive.begin_tool(self.session_id, tool.name, action.args)
        ok = False
        result = f"Tool '{tool.name}' was not approved." if not approved else ""
        if approved:
            if self.on_activity:
                self.on_activity("tool", tool.name)
            try:
                result = self.registry.call(tool.name, action.args)
                ok = True
            except ToolClarification as exc:
                self._clarification = exc
                result = str(exc)
            except ToolError as exc:
                result = str(exc)

        if ok and action.tool.startswith("history."):
            self._history_used = True
            payload = json.loads(result)
            if action.tool == "history.search":
                refs = {
                    (r.get("session_id"), r.get("turn_id") or r.get("record_id"))
                    for r in payload.get("results", [])
                }
                self._recall_ambiguous = len(refs) != 1
            elif any(
                r.get("execution_status") in {"pending", "unknown", "not_verified"}
                for r in payload.get("turns", [])
            ):
                self._recall_ambiguous = True
        if ok and action.tool == "browser.open":
            self._launch_scope = json.loads(result)
        if ok and action.tool == "browser.prepare_open":
            self._fresh_open_plans.add(json.loads(result)["plan_id"])
        if ok and action.tool == "browser.prepare_close":
            self._fresh_plans.add(json.loads(result)["plan_id"])
        outcome: dict[str, Any] = {"approved": approved, "ok": ok, "result": result}
        if self.archive is not None and record_id is not None:
            self.archive.complete_tool(record_id, outcome)

        self._audit_tool(
            correlation_id=action_id,
            tool=tool.name,
            validation_status="valid",
            permission_outcome="approved" if approved else "denied",
            execution_status="ok" if ok else ("failed" if approved else "denied"),
            timing_ms=(time.monotonic() - started) * 1000,
        )
        return ToolEvent(
            tool.name,
            action.args,
            approved,
            ok,
            result,
            needs_choice=self._clarification is not None,
        )

    def _answer(self) -> str:
        prompt = answer_system_prompt(self.persona, self.config)
        if self._prompt_token_count(prompt) > self._context_budget():
            self._trim_history(self._context_budget(), prompt)
        if self._prompt_token_count(prompt) > self._context_budget():
            raise LLMError("Active answer exceeds context budget; tool results remain archived")
        messages = self._messages(prompt)
        parts: list[str] = []
        try:
            for token in self.llm.stream_text(messages):
                self._check_cancel()
                parts.append(token)
                self._partial_answer = "".join(parts)
                if self.on_text is not None:
                    self.on_text(token)
        except LLMError:
            self._partial_answer = "".join(parts)
            raise
        return "".join(parts)

    def _check_cancel(self):
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise TurnCancelled()

    def _publish_tool(self, event):
        self._turn_events.append(event)
        if self.on_tool:
            self.on_tool(event)

    def _audit_tool(
        self,
        *,
        correlation_id: str,
        tool: str,
        validation_status: str,
        permission_outcome: str,
        execution_status: str,
        timing_ms: float | None = None,
    ) -> None:
        if self.audit is not None:
            self.audit.record_tool_call(
                correlation_id=correlation_id,
                tool=tool,
                validation_status=validation_status,
                permission_outcome=permission_outcome,
                execution_status=execution_status,
                timing_ms=timing_ms,
            )

    def _audit_turn(
        self,
        *,
        correlation_id: str,
        routing_source: str,
        iterations: int,
        tools: list[str],
        truncated: bool,
        outcome: str,
    ) -> None:
        if self.audit is not None:
            self.audit.record_turn(
                correlation_id=correlation_id,
                routing_source=routing_source,
                iterations=iterations,
                tools=[name if name in self.registry else "<unknown>" for name in tools],
                truncated=truncated,
                outcome=outcome,
                timing_ms=(time.monotonic() - getattr(self, "_started", time.monotonic())) * 1000,
            )
