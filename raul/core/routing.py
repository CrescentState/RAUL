"""Literal single-action commands; ambiguous requests stay with the model."""

import re

from .actions import Action

_ONES = dict(
    zip(
        (
            "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
            "fifteen sixteen seventeen eighteen nineteen"
        ).split(),
        range(20),
        strict=True,
    )
)
_TENS = dict(
    zip(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(),
        range(20, 100, 10),
        strict=True,
    )
)
_NUMBER = (
    r"(?:\d+|one hundred|hundred|(?:"
    + "|".join(_TENS)
    + r")(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?|"
    + "|".join(_ONES)
    + "|an|a)"
)


def _number(text):
    text = text.casefold().replace("-", " ")
    if text.isdecimal():
        return int(text)
    if text in _ONES or text in _TENS:
        return {**_ONES, **_TENS}[text]
    parts = text.split()
    if len(parts) == 2 and parts[0] in _TENS and parts[1] in _ONES:
        if _ONES[parts[1]] < 10:
            return _TENS[parts[0]] + _ONES[parts[1]]
    return {"a": 1, "an": 1, "hundred": 100, "one hundred": 100}.get(text)


def _system_action(text):
    audio = re.fullmatch(
        r"(mute|unmute)(?:\s+(?:the\s+)?(?:volume|audio|sound|speakers))?", text, re.I
    )
    if audio:
        return Action(
            action="tool", tool="system.mute", args={"muted": audio[1].casefold() == "mute"}
        )
    brightness = re.fullmatch(
        r"(?:set|make|change|adjust) (?:the )?(?:(?:screen|display) )?brightness "
        rf"(?:to )?({_NUMBER})(?:%| percent)?",
        text,
        re.I,
    ) or re.fullmatch(
        rf"use ({_NUMBER})(?:%| percent) (?:screen |display )?brightness",
        text,
        re.I,
    )
    if brightness and (value := _number(brightness[1])) is not None:
        return Action(action="tool", tool="system.brightness", args={"percent": value})
    brightness_delta = re.fullmatch(
        rf"(increase|raise|decrease|lower) (?:the )?(?:screen |display )?brightness by "
        rf"({_NUMBER})(?:%| percent)?",
        text,
        re.I,
    )
    if brightness_delta and (value := _number(brightness_delta[2])) is not None:
        sign = -1 if brightness_delta[1].casefold() in {"decrease", "lower"} else 1
        return Action(action="tool", tool="system.brightness", args={"delta": sign * value})
    for pattern in [
        rf"(increase|raise|decrease|lower) (?:the )?(?:volume|audio) by ({_NUMBER})(?:%| percent)",
        rf"turn (?:the )?(?:volume|audio) (up|down) ({_NUMBER})(?:%| percent)",
        rf"adjust (?:the )?(?:volume|audio) (upward|downward) by ({_NUMBER})(?:%| percent)",
        rf"(add|subtract) ({_NUMBER})(?:%| percent) (?:to|from) (?:the )?(?:volume|audio)",
    ]:
        volume = re.fullmatch(pattern, text, re.I)
        if volume and (value := _number(volume[2])) is not None:
            direction = volume[1].casefold()
            sign = -1 if direction in {"decrease", "lower", "down", "downward", "subtract"} else 1
            return Action(action="tool", tool="system.volume", args={"delta": sign * value})
    duration = (
        re.fullmatch(
            rf"(?:set|start|create) (?:a )?({_NUMBER}) (seconds?|minutes?|hours?) timer",
            text,
            re.I,
        )
        or re.fullmatch(
            rf"(?:set|start|create) (?:a )?timer for ({_NUMBER}) (seconds?|minutes?|hours?)",
            text,
            re.I,
        )
        or re.fullmatch(
            rf"(?:count down|remind me in) ({_NUMBER}) (seconds?|minutes?|hours?)",
            text,
            re.I,
        )
    )
    if duration and (value := _number(duration[1])) is not None:
        return Action(
            action="tool",
            tool="timers.set",
            args={
                "seconds": value * {"s": 1, "m": 60, "h": 3600}[duration[2][0].lower()],
            },
        )
    return None


_DATE = re.compile(
    r"\s*(?:please\s+)?(?:"
    r"what(?:'s| is) (?:the )?(?:current )?(?:local )?(?:date|time)(?: (?:today|now))?"
    r"|what (?:time|day|date) is (?:it|today)|which day is today"
    r"|tell me (?:the )?(?:current )?(?:local )?(?:date|time)"
    r"|give me (?:the )?(?:current )?(?:local )?(?:date|time)(?: now)?"
    r")\s*[.!?]?\s*",
    re.I,
)
_VOLUME = re.compile(
    r"\s*(?:please\s+)?(increase|raise|decrease|lower)\s+(?:the\s+)?(?:volume|audio)"
    r"\s+by\s+(\d{1,3})\s*(?:%|percent)\s*[.!?]?\s*",
    re.I,
)

_NOTE = re.compile(
    r"\s*(?:please\s+)?(?:save\s+a\s+note|write\s+down|remember\s+in\s+a\s+note"
    r"|make\s+a\s+note\s+saying)(?::\s*|\s+|$)(?P<body>.*)",
    re.I | re.S,
)
_ADD = re.compile(
    r"\s*(?:please\s+)?add(?:\s+(?P<body>.*?))?\s+to\s+my\s+notes[.!?]?\s*",
    re.I | re.S,
)
_COMPOUND = re.compile(
    r"(?:\b(?:and\s+then|then|and)\s+|[;\n]\s*)(?:please\s+)?[\"']?"
    r"(?:open|launch|create|close|set|start|read|show|list|delete|remove|tell|give|save|write|"
    r"remember|make|add|cancel|change|increase|raise|lower|decrease|turn|mute|unmute|toggle|use)\b",
    re.I,
)


def literal_action(text: str) -> Action | None:
    if _DATE.fullmatch(text):
        return Action(action="tool", tool="clock.now")
    volume = _VOLUME.fullmatch(text)
    if volume:
        sign = -1 if volume[1].casefold() in {"decrease", "lower"} else 1
        return Action(action="tool", tool="system.volume", args={"delta": sign * int(volume[2])})
    match = _NOTE.fullmatch(text) or _ADD.fullmatch(text)
    if not match:
        return None
    body = (match["body"] or "").strip()
    quoted = re.fullmatch(r"""(['"])(?:\\.|(?!\1)[\s\S])*\1""", body)
    if not quoted and _COMPOUND.search(body):
        return None
    return Action(action="tool", tool="notes.append", args={"text": body})


def browser_launch_action(text: str) -> Action | None:
    # Strip sentence punctuation after the browser name, never inside a name or URL.
    urls = [match.span() for match in re.finditer(r"(?:https?://|about:blank)\S*", text, re.I)]
    text = re.sub(
        r"\b(brave|chrome)[.!?]+(?=\s*(?:and\s+(?:open|visit)\b|$))",
        lambda match: match[0] if any(a <= match.start() < b for a, b in urls) else match[1],
        text,
        flags=re.I,
    )
    listed = re.fullmatch(
        r"\s*(?:please\s+)?(?:list|show)\s+(?:all\s+)?"
        r"(?:available\s+)?(?:browser\s+)?profiles"
        r"(?:\s+(?:in|for)\s+(brave|chrome))?\s*[.!?]?\s*",
        text,
        re.I,
    )
    if listed:
        return Action(action="tool", tool="browser.profiles", args={"browser": listed[1] or ""})
    alias = re.fullmatch(
        r"\s*(?:please\s+)?use\s+(.+?)\s+as\s+(?:an?\s+)?alias\s+for\s+"
        r"(.+?)\s+in\s+(brave|chrome)\s*",
        text,
        re.I,
    )
    if alias:
        return Action(
            action="tool",
            tool="browser.profile_alias",
            args={"browser": alias[3], "alias": alias[1], "profile_id": alias[2]},
        )
    suffix = r"(?:\s+and\s+(?:open|visit)\s+((?:https?://\S+|about:blank)))?\s*"
    guest = re.fullmatch(
        r"\s*(?:please\s+)?open\s+(?:a\s+|the\s+)?guest(?:\s+browser|\s+window|\s+profile)?"
        r"\s+(?:in\s+|on\s+)?(brave|chrome)" + suffix,
        text,
        re.I,
    )
    if guest:
        return Action(
            action="tool",
            tool="browser.prepare_open",
            args={"browser": guest[1], "guest": True, "url": guest[2] or ""},
        )
    target = re.fullmatch(
        r"\s*(?:please\s+)?open\s+(?:(?:a|another|one|the)\s+)?(?:new\s+)?"
        r"(tab|window)\s+(?:in|inside|on)\s+(?:(?:the|my)\s+)?"
        r"(.+?)(?:\s+profile)?\s+(?:in|on)\s+(brave|chrome)" + suffix,
        text,
        re.I,
    )
    if target:
        return Action(
            action="tool",
            tool="browser.prepare_open",
            args={
                "browser": target[3],
                "profile": _profile_label(target[2]),
                "new_tab": target[1].casefold() == "tab",
                "url": target[4] or "",
            },
        )
    named = re.fullmatch(
        r"\s*(?:please\s+)?(?:open|launch)\s+(?:(?:the|my)\s+)?(.+?)\s+"
        r"(?:profile\s+)?in\s+(brave|chrome)" + suffix,
        text,
        re.I,
    )
    if named and not named[1].casefold().startswith(("https://", "http://")):
        if re.match(r"(?:(?:a|the|new|another|one)\s+)*(?:tab|window)\b", named[1], re.I):
            return None
        return Action(
            action="tool",
            tool="browser.prepare_open",
            args={
                "browser": named[2],
                "profile": _profile_label(named[1]),
                "url": named[3] or "",
            },
        )
    address = re.fullmatch(
        r"\s*(?:please\s+)?open\s+((?:https?://\S+|about:blank))\s+in\s+"
        r"(?:(.+?)\s+profile\s+in\s+)?(brave|chrome)\s*",
        text,
        re.I,
    )
    if address:
        return Action(
            action="tool",
            tool="browser.prepare_open",
            args={"browser": address[3], "profile": address[2] or "", "url": address[1]},
        )
    return None


def _profile_label(text):
    if len(text) > 1 and text[0] in {"'", '"'} and text[-1] == text[0]:
        return text[1:-1]
    return text


def command_action(user_text, registry):
    """Resolve an exact owner command without consulting untrusted context."""
    user_text = re.sub(r"^\s*(?:can|could|would) you\s+(?:please\s+)?", "", user_text, flags=re.I)
    many = re.fullmatch(r"\s*(?:please )?close (?:these )?tabs:?\s+([\w:, -]+)\s*", user_text, re.I)
    if many:
        keys = re.split(r"(?:\s+and\s+|[\s,]+)", many[1].strip())
        if keys and all(re.fullmatch(r"[\w-]+:t:\d+", key) for key in keys):
            return Action(
                action="tool",
                tool="browser.prepare_close",
                args={
                    "kind": "tabs",
                    "tab_ids": list(dict.fromkeys(keys)),
                },
            )
    scoped = re.fullmatch(
        r"\s*(?:please )?(close|list|show) (?:(all) )?(tabs|windows|browsers) "
        r"in (.+?)(?: profile)? in (brave|chrome)\s*[.!?]?",
        user_text,
        re.I,
    )
    if scoped:
        args = {"browser": scoped[5], "profile": scoped[4]}
        if scoped[1].casefold() == "close":
            return Action(
                action="tool",
                tool="browser.prepare_close",
                args={
                    **args,
                    "kind": "tabs" if scoped[3].casefold() == "tabs" else "windows",
                    "all_matches": bool(scoped[2]),
                    "latest": not scoped[2] and scoped[3].casefold() != "tabs",
                },
            )
        return Action(action="tool", tool="browser.list", args=args)
    exact = re.fullmatch(
        r"\s*(?:please )?close (tab|window) ([\w-]+:(t|w):\d+)\s*[.!?]?", user_text, re.I
    )
    if exact and (exact[1].lower(), exact[3].lower()) in {("tab", "t"), ("window", "w")}:
        return Action(
            action="tool",
            tool="browser.prepare_close",
            args=(
                {"kind": "tabs", "tab_ids": [exact[2]]}
                if exact[3].lower() == "t"
                else {"kind": "windows", "window_id": exact[2]}
            ),
        )
    direct = re.fullmatch(
        r"\s*(?:please )?open (?:the )?(browser|brave|chrome)\s*[.!]?", user_text, re.I
    )
    next_action = literal_action(user_text)
    if direct and "system.open_app" in registry:
        next_action = Action(
            action="tool", tool="system.open_app", args={"name": direct[1].lower()}
        )

    direct_close = re.fullmatch(
        r"\s*(?:please )?close (?:the )?(?:(all) )?"
        r"(brave|chrome|browser|browsers|tabs)\s*[.!]?",
        user_text,
        re.I,
    )
    if direct_close and "browser.prepare_close" in registry:
        bulk = bool(direct_close[1])
        target = direct_close[2].lower()
        next_action = Action(
            action="tool",
            tool="browser.prepare_close",
            args={
                "kind": "tabs" if target == "tabs" else "windows",
                "browser": target if target in {"brave", "chrome"} else "",
                "all_matches": bulk,
                "latest": not bulk,
            },
        )

    if not direct_close and "browser.prepare_close" in registry:
        named = re.fullmatch(
            r"\s*(?:please )?close (?:the )?(?:(all) )?(.+?) (tabs?|windows?)"
            r"(?: (?:in|on) (brave|chrome))?\s*[.!]?",
            user_text,
            re.I,
        )
        containing = re.fullmatch(
            r"\s*(?:please )?close (?:the )?window (?:containing|with) (.+?)\s*[.!]?",
            user_text,
            re.I,
        )
        if named or containing:
            query = named[2].strip() if named else containing[1].strip()
            browser_name = (named[4] or "") if named else ""
            if query.lower() in {"brave", "chrome"}:
                browser_name, query = query, ""
            args = {
                "kind": "windows"
                if containing or named[3].lower().startswith("window")
                else "tabs",
                "query": query,
                "browser": browser_name,
                "all_matches": bool(named and named[1]),
            }
            if query.lower() == "latest" and args["kind"] == "windows":
                args.update(query="", latest=True)
            if query.lower() == "its":
                args.update(query="", profile="__launched__", all_matches=True)
            next_action = Action(action="tool", tool="browser.prepare_close", args=args)
            direct_close = True

        scoped_all = re.fullmatch(
            r"\s*(?:please )?close all (tabs|windows|browsers) (?:in|on) "
            r"(brave|chrome)\s*[.!]?",
            user_text,
            re.I,
        )
        if scoped_all:
            next_action = Action(
                action="tool",
                tool="browser.prepare_close",
                args={
                    "kind": "tabs" if scoped_all[1].lower() == "tabs" else "windows",
                    "browser": scoped_all[2],
                    "all_matches": True,
                },
            )
            direct_close = True

    launch_action = (
        browser_launch_action(user_text)
        if "browser.prepare_open" in registry
        or "browser.profile_alias" in registry
        or "browser.profiles" in registry
        else None
    )
    if launch_action:
        next_action = launch_action
    if next_action is None:
        text = re.sub(r"^\s*please\s+", "", user_text, flags=re.I).strip().rstrip(".!?")
        fixed = {
            "toggle mute": "system.mute",
            "read my notes": "notes.read",
            "read notes": "notes.read",
            "list timers": "timers.list",
            "show timers": "timers.list",
            "list browsers": "browser.list",
            "show browser tabs": "browser.list",
            "list tabs": "browser.list",
            "show its tabs": "browser.list",
            "list its tabs": "browser.list",
            "show my recent notes": "notes.read",
            "what notes have i saved": "notes.read",
            "list my latest notes": "notes.read",
            "retrieve my notes": "notes.read",
            "list browser tabs": "browser.list",
            "show all browser windows": "browser.list",
            "which tabs are open": "browser.list",
            "list my chrome and brave windows": "browser.list",
            "show tabs and profile names": "browser.list",
            "show my browser windows and tabs": "browser.list",
        }
        if text.casefold() in fixed:
            return Action(
                action="tool",
                tool=fixed[text.casefold()],
                args=({"profile": "__launched__"} if "its tabs" in text.casefold() else {}),
            )
        system = _system_action(text)
        if system:
            return system
        match = re.fullmatch(
            r"(?:set\s+)?brightness\s+(?:to\s+)?(\d{1,3})(?:%| percent)?", text, re.I
        )
        if match:
            return Action(action="tool", tool="system.brightness", args={"percent": int(match[1])})
        match = re.fullmatch(
            r"(?:set|start) (?:a )?timer (?:for )?(\d+) (seconds?|minutes?|hours?)"
            r"(?: (?:called|named) (.+))?",
            text,
            re.I,
        )
        if match:
            scale = {"s": 1, "m": 60, "h": 3600}[match[2][0].lower()]
            return Action(
                action="tool",
                tool="timers.set",
                args={
                    "seconds": int(match[1]) * scale,
                    "label": match[3] or "",
                },
            )
        match = re.fullmatch(r"cancel (?:timer )?(t\d+)", text, re.I)
        if match:
            return Action(action="tool", tool="timers.cancel", args={"timer_id": match[1].lower()})
        match = re.fullmatch(r"(?:open|launch) (?:the )?([\w -]+)", text, re.I)
        if match:
            return Action(action="tool", tool="system.open_app", args={"name": match[1].lower()})
    return next_action


def command_steps(text, registry):
    """Parse requested effects only from owner text, preserving quoted note bodies."""
    text = re.sub(r"^\s*(?:can|could|would) you\s+(?:please\s+)?", "", text, flags=re.I)
    # A fully quoted note is one payload, even when its text resembles commands.
    note = literal_action(text)
    if note and note.tool == "notes.append":
        return [(note, False)]
    boundaries = []
    quote = None
    for match in re.finditer(
        r"""(?<!\\)["']|(?:\s+and(?:\s+then)?\s+|\s+then\s+|;\s*|\n\s*)"""
        r"(?=(?:please\s+)?(?:open|launch|create|close|set|start|cancel|read|list|show|save|write|"
        r"remember|make|add|tell|give|increase|raise|lower|decrease|mute|unmute|toggle|use)\b)",
        text,
        re.I,
    ):
        token = match[0]
        if token in {'"', "'"}:
            # Apostrophes within words are not quotation delimiters.
            if (
                token == "'"
                and quote is None
                and match.start()
                and text[match.start() - 1].isalnum()
                and match.end() < len(text)
                and text[match.end()].isalnum()
            ):
                continue
            if quote is None:
                quote = token
            elif quote == token:
                quote = None
        elif quote is None:
            boundaries.append((match.start(), match.end()))
    pieces = []
    start = 0
    for left, right in boundaries:
        pieces.append(text[start:left])
        start = right
    pieces.append(text[start:])
    steps = []
    for piece in pieces:
        create = bool(re.match(r"\s*(?:please\s+)?create\s+", piece, re.I))
        if create and re.search(r"\bprofile\b|\bin (?:brave|chrome)\b", piece, re.I):
            piece = re.sub(r"\bcreate\b", "open", piece, count=1, flags=re.I)
        else:
            create = False
        # A URL immediately after a launch belongs to that launch's window.
        url = re.fullmatch(r"\s*(?:open|visit)\s+((?:https?://\S+|about:blank))\s*", piece, re.I)
        if url and steps and steps[-1][0].tool == "browser.prepare_open":
            if steps[-1][0].args.get("url"):
                return None
            steps[-1][0].args["url"] = url[1]
            continue
        action = command_action(piece, registry)
        if action and action.args.get("new_tab"):
            create = False
        if action is None or (create and action.tool != "browser.prepare_open"):
            return None
        steps.append((action, create))
    return steps
