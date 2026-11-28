"""Authenticated loopback transport for paired browser extensions."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..tools.registry import ToolError


class Connection(BaseModel):
    profile_id: str = Field(default="", max_length=512)
    browser: str = Field(min_length=1, max_length=80)
    profile: str = Field(min_length=1, max_length=256)
    session: str = Field(min_length=1, max_length=100)


class BrowserBridge:
    def __init__(self, token: str, port: int = 8765, *, include_guest: bool = True) -> None:
        self.include_guest = include_guest
        self.token = token
        self.port = port
        self.condition = threading.Condition()
        self.clients: dict[str, dict[str, Any]] = {}
        self.pending: dict[str, dict[str, Any]] = {}
        self.server: ThreadingHTTPServer | None = None

    def poll(self, connection: Connection) -> dict:
        with self.condition:
            poll_id = secrets.token_hex(8)
            self.clients[connection.session] = {
                "poll_id": poll_id,
                **connection.model_dump(),
                "seen": time.monotonic(),
            }
            self.condition.notify_all()
            self.condition.wait_for(
                lambda: (
                    self.clients[connection.session]["poll_id"] != poll_id
                    or any(
                        item["session"] == connection.session and not item["sent"]
                        for item in self.pending.values()
                    )
                ),
                timeout=20,
            )
            if self.clients[connection.session]["poll_id"] != poll_id:
                return {}
            for request_id, item in self.pending.items():
                if item["session"] == connection.session and not item["sent"]:
                    item["sent"] = True
                    return {"id": request_id, **item["command"]}
            return {}

    def result(self, request_id: str, session: str, result: dict) -> None:
        with self.condition:
            item = self.pending.get(request_id)
            if item is None or item["session"] != session:
                raise ValueError("Unknown or expired command")
            item["result"] = result
            self.condition.notify_all()

    def guest(self, command: dict) -> dict:
        if not self.include_guest:
            return {"windows": []}
        try:
            result = subprocess.run(
                ["/usr/bin/python3", str(Path(__file__).with_name("guest.py"))],
                input=json.dumps(command),
                text=True,
                capture_output=True,
                timeout=30,
                check=True,
            )
            payload = json.loads(result.stdout)
            if payload.get("error"):
                raise ToolError(payload["error"])
            return payload
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise ToolError(f"Guest accessibility unavailable: {exc}") from exc

    def request(self, session: str, command: dict) -> dict:
        if session.startswith("guest-"):
            return self.guest({**command, "session": session})
        request_id = secrets.token_hex(16)
        with self.condition:
            self.pending[request_id] = {
                "session": session,
                "command": command,
                "sent": False,
                "result": None,
            }
            self.condition.notify_all()
            try:
                ready = self.condition.wait_for(
                    lambda: self.pending[request_id]["result"] is not None,
                    timeout=25,
                )
                if not ready:
                    raise ToolError(
                        "Browser command timed out; outcome unknown. Do not retry closing."
                    )
                result = self.pending[request_id]["result"]
                if result.get("error"):
                    raise ToolError(str(result["error"]))
                return result
            finally:
                self.pending.pop(request_id, None)

    def connected(self) -> list[dict]:
        with self.condition:
            return [
                dict(client)
                for client in self.clients.values()
                if time.monotonic() - client["seen"] < 55
            ]

    def start(self) -> None:
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                if not secrets.compare_digest(
                    self.headers.get("Authorization", "").encode(),
                    f"Bearer {bridge.token}".encode(),
                ):
                    self.send_error(401)
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 2_000_000:
                        raise ValueError("Invalid body size")
                    body = json.loads(self.rfile.read(size))
                    if self.path == "/poll":
                        result = bridge.poll(Connection.model_validate(body))
                    elif self.path == "/result":
                        if not isinstance(body["result"], dict):
                            raise ValueError("Invalid result")
                        bridge.result(body["id"], body["session"], body["result"])
                        result = {}
                    else:
                        self.send_error(404)
                        return
                    encoded = json.dumps(result).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(encoded)))
                    self.end_headers()
                    self.wfile.write(encoded)
                except (ValueError, KeyError, TypeError):
                    self.send_error(400, "Invalid browser message")
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()


def pairing_token(path: Path) -> str:
    """Persist one owner-only credential across CLI restarts."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        path.chmod(0o600)
        token = path.read_text().strip()
        if len(token) < 32:
            raise ValueError("Invalid browser pairing token file") from None
        return token
    with os.fdopen(fd, "w") as handle:
        token = secrets.token_urlsafe(32)
        handle.write(token)
    return token
