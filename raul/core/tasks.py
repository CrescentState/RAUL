"""Execute commands resolved from owner text, retaining only unresolved selections."""

import json
import time
import uuid

from ..browser import profiles
from ..safety.permissions import Tier
from ..tools.registry import ToolClarification, ToolError
from .actions import Action
from .responses import tool_response
from .routing import command_steps
from .state import Choice, Clarification


class RequestedTasks:
    def __init__(self, agent):
        self.agent = agent
        self.pending = None
        self.failed = False

    def clarification(self):
        pending = self.pending
        if not pending or time.monotonic() >= pending["time"] + 120:
            return None
        return Clarification(
            pending["id"],
            pending["message"],
            tuple(Choice(c["id"], c["label"]) for c in pending["choices"]),
            pending["time"] + 120,
        )

    def run(self, text):
        agent = self.agent
        self.failed = False
        events = []
        receipts = []
        steps = command_steps(text, agent.registry)
        if text.strip().casefold() in {"cancel", "never mind", "nevermind"}:
            self.pending = None
            return "Pending task cancelled.", events
        if self.pending:
            pending = self.pending
            self.pending = None
            if time.monotonic() - pending["time"] > 120:
                if steps:
                    return self.run(text)
                return (
                    "The selection expired. Please repeat the task using current targets.",
                    events,
                )
            answer = text.strip().casefold().rstrip(".!?")
            choices = pending["choices"]
            chosen = None
            if answer.isdecimal() and 1 <= int(answer) <= len(choices):
                chosen = choices[int(answer) - 1]
            elif answer in {"yes", "y", "create it"} and pending.get("creation"):
                chosen = choices[0]
            else:
                matches = [
                    c
                    for c in choices
                    if answer in {c["label"].casefold(), c.get("name", "").casefold()}
                ]
                if len(matches) == 1:
                    chosen = matches[0]
            if chosen:
                target = chosen.get("target")
                if target:
                    try:
                        current = profiles.resolve(target["browser"], target["id"])
                        if current != target:
                            raise ToolError(
                                "Profile changed; repeat the request with current names."
                            )
                    except ToolError as exc:
                        return self._failed(pending.get("receipts", []), str(exc)), events
                steps = pending["steps"]
                index = pending["index"]
                action, create = steps[index]
                steps[index] = (
                    action.model_copy(update={"args": {**action.args, **chosen.get("args", {})}}),
                    create or chosen.get("create", False),
                )
                receipts = pending.get("receipts", [])
                agent._launch_scope = pending.get("scope")
            elif not steps:
                if answer in {"no", "n"}:
                    return "Pending task cancelled.", events
                self.pending = pending
                return self._question(pending), events
        if not steps:
            return None

        def call(action):
            if action.args.get("profile") == "__launched__":
                if not agent._launch_scope:
                    action = Action(action="tool", tool="<unresolved browser reference>")
                else:
                    scope = agent._launch_scope
                    action = action.model_copy(
                        update={
                            "args": {
                                **action.args,
                                "browser": scope["browser"],
                                "profile": scope["profile"],
                                "profile_id": scope.get("profile_id", ""),
                            }
                        }
                    )
            if agent.audit:
                agent.audit.record(
                    "decision",
                    correlation_id=agent._correlation_id,
                    routing_source="deterministic",
                    action="tool",
                    tool=action.tool if action.tool in agent.registry else "<unknown>",
                )
            event = agent._run_tool(action, correlation_id=agent._correlation_id, requested=True)
            events.append(event)
            agent.history.add_tool_result(event.name, event.result)
            agent._publish_tool(event)
            return event

        def pause(index, choices, message, creation=False):
            for choice in choices:
                choice["id"] = uuid.uuid4().hex
            self.pending = {
                "id": uuid.uuid4().hex,
                "steps": steps,
                "index": index,
                "choices": choices,
                "message": message,
                "creation": creation,
                "time": time.monotonic(),
                "receipts": receipts,
                "scope": agent._launch_scope,
            }
            return self._question(self.pending), events

        prepared = {}
        future_profiles = {}
        dependencies = {}
        launches = {}
        launched = False
        for index, (action, create) in enumerate(steps):
            try:
                try:
                    spec = agent.registry.get(action.tool)
                    spec.validate(action.args)
                    if spec.tier is Tier.BLOCKED:
                        event = call(action)
                        return self._failed(
                            receipts, tool_response(event.name, event.result, ok=event.ok)
                        ), events
                except (ToolError, ValueError):
                    event = call(action)
                    return self._failed(
                        receipts, tool_response(event.name, event.result, ok=event.ok)
                    ), events
                if action.tool == "notes.append" and not action.args.get("text", "").strip():
                    return "What should I write in the note?", events
                profile_key = (
                    action.args.get("browser", "").casefold(),
                    action.args.get("profile", "").casefold(),
                )
                if (
                    action.tool in {"browser.prepare_open", "browser.prepare_close", "browser.list"}
                    and profile_key in future_profiles
                ):
                    dependencies[index] = future_profiles[profile_key]
                    continue
                if action.tool == "browser.profile_alias":
                    target = profiles.resolve(action.args["browser"], action.args["profile_id"])
                    if target is None:
                        return "Alias target does not exist. Select an available profile.", events
                    action.args["profile_id"] = target["id"]
                if action.tool in {"browser.prepare_close", "browser.list"} and (
                    action.args.get("profile", "").casefold() not in {"", "guest", "__launched__"}
                    or action.args.get("profile_id")
                ):
                    target = profiles.resolve(
                        action.args["browser"],
                        action.args.get("profile_id") or action.args["profile"],
                    )
                    if target is None:
                        return "Profile not found. Select an available profile.", events
                    action.args.update(profile=target["name"], profile_id=target["id"])
                if action.tool not in {"browser.prepare_open", "browser.prepare_close"}:
                    continue
                if (
                    action.tool == "browser.prepare_close"
                    and action.args.get("profile") == "__launched__"
                    and launched
                ):
                    # Its target may not exist until the preceding launch completes.
                    continue
                event = call(action)
                if not event.ok:
                    clarification = agent._clarification
                    if clarification:
                        choices = clarification.choices
                        if action.tool == "browser.prepare_open":
                            choices = self._profiles(choices, "profile")
                        return pause(index, choices, str(clarification))
                    return self._failed(
                        receipts, tool_response(event.name, event.result, ok=event.ok)
                    ), events
                plan = json.loads(event.result)
                if action.tool == "browser.prepare_open":
                    if create and not plan["create_required"]:
                        return self._failed(
                            receipts,
                            "That profile already exists. Ask to open it, or choose a new name.",
                        ), events
                    if plan["create_required"] and not create:
                        if plan.get("new_tab"):
                            choices = self._profiles(plan["available_profiles"], "profile")
                            if not choices:
                                return (
                                    "That profile was not found; no available profiles could be "
                                    "selected. No tab or profile was created.",
                                    events,
                                )
                            return pause(
                                index,
                                choices,
                                f"Profile {plan['profile']!r} was not found. "
                                "Choose an existing profile for the new tab, or cancel.",
                            )
                        choices = [{"label": "Create " + plan["profile"], "create": True}]
                        choices += self._profiles(plan["available_profiles"], "profile")
                        return pause(
                            index,
                            choices,
                            f"Profile {plan['profile']!r} was not found. "
                            "Create it or choose an existing profile?",
                            creation=True,
                        )
                    launched = True
                    if create and plan["create_required"]:
                        future_profiles[profile_key] = index
                prepared[index] = plan["plan_id"]
            except ToolClarification as exc:
                return pause(index, self._profiles(exc.choices, "profile_id"), str(exc))
            except (ToolError, ValueError) as exc:
                return self._failed(receipts, str(exc)), events

        for index, (action, _create) in enumerate(steps):
            if index in dependencies:
                target = launches[dependencies[index]]
                args = {**action.args, "profile": target["profile_id"]}
                if action.tool != "browser.prepare_open":
                    args.update(profile=target["profile"], profile_id=target["profile_id"])
                action = action.model_copy(update={"args": args})
                steps[index] = (action, _create)
            if action.tool in {"browser.prepare_open", "browser.prepare_close"}:
                if index not in prepared:
                    event = call(action)
                    if not event.ok:
                        if agent._clarification:
                            # Earlier effects are excluded from the resumed request.
                            steps = steps[index:]
                            return pause(0, agent._clarification.choices, str(agent._clarification))
                        return self._failed(
                            receipts, tool_response(event.name, event.result, ok=event.ok)
                        ), events
                    prepared[index] = json.loads(event.result)["plan_id"]
                action = Action(
                    action="tool",
                    tool=(
                        "browser.open" if action.tool == "browser.prepare_open" else "browser.close"
                    ),
                    args={"plan_id": prepared[index]},
                )
            event = call(action)
            if not event.ok:
                return self._failed(
                    receipts, tool_response(event.name, event.result, ok=event.ok)
                ), events
            receipts.append(tool_response(event.name, event.result))
            if event.name == "browser.open":
                launches[index] = json.loads(event.result)
        return "\n".join(receipts), events

    @staticmethod
    def _profiles(items, argument):
        return [
            {
                "label": f"{p['name']} ({p['browser']})"
                + (
                    f" / {p['directory']}"
                    if sum(q["name"].casefold() == p["name"].casefold() for q in items) > 1
                    else ""
                ),
                "name": p["name"],
                "args": {argument: p["id"]},
                "target": p.copy(),
            }
            for p in items
        ]

    @staticmethod
    def _question(pending):
        return "\n".join(
            [
                *pending.get("receipts", []),
                pending["message"],
                *[f"{i}. {c['label']}" for i, c in enumerate(pending["choices"], 1)],
                "Reply with a number, or cancel.",
            ]
        )

    def _failed(self, receipts, message):
        self.failed = True
        return "\n".join([*receipts, message, "Stopped; remaining actions were not run."])
