"""Command-line interface for RAUL."""

from __future__ import annotations

import argparse
import getpass
import grp
import json
import os
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from .browser import profiles as profile_service
from .config import ConfigError, load_config
from .core.agent import ToolEvent
from .core.llm import LLMClient, LLMError
from .core.responses import tool_response
from .memory import keyring
from .memory.archive import ArchiveError, ConversationArchive
from .memory.unlock import unlock_archive
from .runtime import open_session
from .safety.audit import AuditError, AuditLog
from .tools import browser, browser_launch, build_registry
from .tools.system import resolve_desktop_file

console = Console()


def _load(args: argparse.Namespace):
    try:
        return load_config(args.config)
    except ConfigError as exc:
        console.print(f"[red]config error:[/] {exc}")
        return None


def _doctor(args: argparse.Namespace) -> int:
    config = _load(args)
    if config is None:
        return 1

    model_ok = config.llm.model_path.is_file()
    persona_ok = config.persona_file.is_file()
    data_ok = config.paths.data_dir.is_dir()

    with LLMClient(config.llm) as client:
        server_ok = client.health()

    table = Table(title="RAUL doctor")
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_row("config", f"[green]ok[/]  {config.llm.base_url}")
    table.add_row(
        "persona",
        f"[green]ok[/]  {config.persona_file}"
        if persona_ok
        else f"[red]missing[/]  {config.persona_file}",
    )
    table.add_row(
        "model file",
        f"[green]ok[/]  {config.llm.model_path}"
        if model_ok
        else f"[red]missing[/]  {config.llm.model_path}",
    )
    table.add_row(
        "llama-server",
        "[green]reachable[/]" if server_ok else "[yellow]not reachable[/]",
    )
    table.add_row(
        "data dir",
        f"[green]ok[/]  {config.paths.data_dir}" if data_ok else "[red]missing[/]",
    )

    try:
        video_gid = grp.getgrnam("video").gr_gid
        video_ok = video_gid in os.getgroups()
    except KeyError:
        video_ok = False
    backlight_ok = any(
        os.access(path, os.W_OK) for path in Path("/sys/class/backlight").glob("*/brightness")
    )
    if backlight_ok:
        brightness_status = "[green]writable[/]"
    elif video_ok:
        brightness_status = "[yellow]not writable[/] (udev/backlight missing)"
    else:
        brightness_status = "[yellow]not writable[/] (log out/in to pick up 'video' group)"
    table.add_row("brightness", brightness_status)

    missing_apps = [
        f"{name}->{desktop}"
        for name, desktop in config.tools.system.apps.items()
        if resolve_desktop_file(desktop) is None
    ]
    table.add_row(
        "configured apps",
        "[green]ok[/]" if not missing_apps else f"[yellow]missing:[/] {', '.join(missing_apps)}",
    )

    console.print(table)
    return 0 if model_ok and persona_ok and server_ok else 1


def _confirm(tool: str, args: dict[str, Any]) -> bool:
    if tool == "browser.open":
        try:
            plan = profile_service.preview(args.get("plan_id", ""))
        except Exception as exc:
            console.print(str(exc), markup=False)
            return False
        if plan["create_required"]:
            console.print(
                "Requested profile not found. Creation needs your approval.", style="yellow"
            )
            available, _ = profile_service.inventory(plan["browser"])
            console.print(
                "Existing profiles: " + ", ".join(p["name"] for p in available), markup=False
            )
            console.print(
                "Decline creation if you meant an existing profile; map an alias instead."
            )
        label = "Guest" if plan["guest"] else plan["profile"]
        verb = "CREATE local signed-out profile and launch" if plan["create_required"] else "Launch"
        console.print(
            f"{verb}: {plan['browser']} / {label} / {plan['url'] or 'blank page'}?", markup=False
        )
    elif tool == "browser.profile_alias":
        try:
            target = profile_service.resolve(args["browser"], args["profile_id"])
            if target is None:
                return False
            console.print(
                f"Remember {args['alias']} means {target['name']} in {args['browser']}?",
                markup=False,
            )
        except Exception as exc:
            console.print(str(exc), markup=False)
            return False
    elif tool == "browser.close":
        try:
            preview = browser.close_preview(args.get("plan_id", ""))
        except Exception as exc:
            console.print(str(exc), markup=False)
            return False
        console.print("Close these exact tabs?", style="yellow")
        for window in preview["windows"]:
            console.print(
                f"{window['browser']} / {window['profile']} / {window['id']}", markup=False
            )
            for tab in window["tabs"]:
                console.print(f"  {tab['key']}: {tab['title']} — {tab['url']}", markup=False)
    else:
        console.print(f"Confirmation required: {tool} {args}", style="yellow", markup=False)
    try:
        reply = console.input("Approve? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        console.print()
        return False
    return reply.strip().lower() in {"y", "yes"}


def _archive_passphrase() -> str:
    return getpass.getpass("Archive passphrase: ")


def _unlock_archive(archive):
    unlock_archive(
        archive,
        passphrase=_archive_passphrase,
        confirmation=lambda: getpass.getpass("Confirm archive passphrase: "),
        notify=lambda text: console.print(text, markup=False),
    )


def _chat(args: argparse.Namespace) -> int:
    config = _load(args)
    if config is None:
        return 1
    stream_state = {"started": False}

    def on_text(token: str) -> None:
        if not stream_state["started"]:
            console.print("[bold green]Raul:[/] ", end="")
            stream_state["started"] = True
        console.print(token, end="", markup=False, highlight=False)

    def on_tool(event: ToolEvent) -> None:
        if event.needs_choice:
            status = "choice needed"
        elif not event.approved:
            status = "denied"
        elif event.ok:
            status = "ok"
        else:
            status = "failed"
        detail = "" if event.ok else f" — {event.result[:100]}"
        console.print(f"  · {event.name} ({status}){detail}", style="dim", markup=False)

    def notice(kind, value):
        if kind in {"notice", "timer"}:
            console.print(value, markup=False)

    with open_session(
        config,
        password=lambda prompt: getpass.getpass(prompt + ": "),
        notify=notice,
        on_text=on_text,
        on_tool=on_tool,
        confirm=_confirm,
        unlock=_unlock_archive,
    ) as session:
        agent = session.agent
        registry = session.registry
        console.print("[dim]Type /quit to exit, /tools to list tools, /reset to clear history.[/]")

        while True:
            try:
                line = console.input("[bold cyan]You:[/] ")
            except (EOFError, KeyboardInterrupt):
                console.print()
                break

            command = line.strip()
            if command in {"/quit", "/exit"}:
                break
            if command == "/tools":
                for name in registry.names():
                    tool = registry.get(name)
                    console.print(
                        f"  [bold]{name}[/] [dim]({tool.tier.value})[/] — {tool.description}"
                    )
                continue
            if command == "/profiles":
                try:
                    console.print(
                        tool_response("browser.profiles", browser_launch.profiles()), markup=False
                    )
                except Exception as exc:
                    console.print(str(exc), markup=False)
                continue
            if command == "/browsers":
                try:
                    console.print(tool_response("browser.list", browser.list_tabs()), markup=False)
                except Exception as exc:
                    console.print(str(exc), markup=False)
                continue
            if command == "/reset":
                agent.reset()
                console.print("[dim]History cleared.[/]")
                continue
            if not command:
                continue

            stream_state["started"] = False
            try:
                agent.respond(command)
            except (LLMError, ArchiveError, AuditError) as exc:
                console.print(f"Operation stopped: {exc}", markup=False)
                if isinstance(exc, (ArchiveError, AuditError)):
                    return 1
                continue
            console.print()
    return 0


def _history(args: argparse.Namespace) -> int:
    config = _load(args)
    if config is None:
        return 1
    archive_path = config.paths.data_dir / "conversation-archive.sqlite3"
    archive = ConversationArchive(
        archive_path, audit=AuditLog(config.paths.log_dir / "audit.jsonl")
    )
    try:
        if args.action == "forget-key":
            available, _ = keyring.request("forget", archive.keyring_identity)
            console.print(
                "Remembered archive key removed." if available else "Desktop keyring unavailable.",
                markup=False,
            )
            return 0 if available else 1
        _unlock_archive(archive)
        registry = build_registry(config, archive)
        action = args.action
        if action == "list":
            console.print(json.dumps(archive.sessions()))
        elif action == "stats":
            console.print(json.dumps(archive.stats()))
        elif action == "search":
            result = json.loads(
                registry.call("history.search", {"query": args.target or "", "limit": 10})
            )
            console.print(json.dumps(result, ensure_ascii=False), markup=False)
        elif action == "show":
            if not args.target:
                raise ArchiveError("history show requires a session ID")
            console.print(json.dumps(archive.turns(args.target), ensure_ascii=False), markup=False)
        elif action == "delete":
            session_id = args.target or ""
            if not session_id:
                console.print("[red]history delete requires a session id.[/]")
                return 1
            count = archive.delete_session(session_id)
            console.print(f"Deleted {count} archived records for {session_id}.")
        elif action == "compact":
            now = datetime.now(UTC)
            for session_id in archive.sessions():
                console.print(json.dumps(archive.compact_session(session_id, 30, now)))
        return 0
    finally:
        archive.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="raul", description="Local AI butler")
    parser.add_argument("--config", default=None, help="path to config.toml")
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("doctor", help="check configuration, model and server")
    chat_parser = subparsers.add_parser("chat", help="start a text conversation")
    chat_parser.add_argument("--plain", action="store_true", help="use scrolling plain chat")
    history_parser = subparsers.add_parser("history", help="inspect the private encrypted archive")
    history_parser.add_argument(
        "action", choices=["list", "search", "show", "delete", "compact", "stats", "forget-key"]
    )
    history_parser.add_argument("target", nargs="?", default=None)

    args = parser.parse_args(argv)
    if args.command == "doctor":
        return _doctor(args)
    if args.command == "chat":
        try:
            if not args.plain and sys.stdin.isatty() and sys.stdout.isatty():
                from .tui.app import RaulApp

                return RaulApp(config_path=args.config).run() or 0
            return _chat(args)
        except (ArchiveError, AuditError, LLMError, ValueError, OSError, sqlite3.Error) as exc:
            console.print(f"Chat stopped: {exc}", markup=False)
            return 1
    if args.command == "history":
        try:
            return _history(args)
        except (ArchiveError, AuditError, OSError, sqlite3.Error) as exc:
            console.print(f"History operation stopped: {exc}", markup=False)
            return 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
