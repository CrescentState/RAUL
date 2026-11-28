"""Structured audit logging for turns and tool calls.

Audit payloads are metadata-only: prompts, conversation text, tool arguments
and results, URLs, and archive excerpts are excluded. Outcomes are classified
as completed, failed, denied, interrupted, or unknown.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class AuditError(RuntimeError):
    """Raised when the audit log cannot be written."""


class AuditLog:
    """Appends JSON-lines metadata events for later inspection."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, event: str, **fields: Any) -> None:
        """Legacy generic recorder; callers must supply metadata-only fields."""
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "event": event,
            **fields,
        }
        allowed = {
            "ts",
            "event",
            "correlation_id",
            "routing_source",
            "action",
            "tool",
            "count",
            "outcome",
            "timing_ms",
        }
        self._write({key: value for key, value in payload.items() if key in allowed})

    def record_turn(
        self,
        *,
        correlation_id: str,
        routing_source: str,
        iterations: int,
        tools: list[str],
        truncated: bool,
        outcome: str,
        timing_ms: float | None = None,
    ) -> None:
        self._write(
            {
                "ts": datetime.now(UTC).isoformat(),
                "event": "turn",
                "correlation_id": correlation_id,
                "routing_source": routing_source,
                "iterations": iterations,
                "tools": list(tools),
                "truncated": truncated,
                "outcome": outcome,
                "timing_ms": timing_ms,
            }
        )

    def record_tool_call(
        self,
        *,
        correlation_id: str,
        tool: str,
        validation_status: str,
        permission_outcome: str,
        execution_status: str,
        timing_ms: float | None = None,
    ) -> None:
        self._write(
            {
                "ts": datetime.now(UTC).isoformat(),
                "event": "tool_call",
                "correlation_id": correlation_id,
                "tool": tool,
                "validation_status": validation_status,
                "permission_outcome": permission_outcome,
                "execution_status": execution_status,
                "timing_ms": timing_ms,
            }
        )

    def record_archive_operation(
        self,
        *,
        correlation_id: str,
        operation: str,
        outcome: str,
        timing_ms: float | None = None,
    ) -> None:
        self._write(
            {
                "ts": datetime.now(UTC).isoformat(),
                "event": "archive",
                "correlation_id": correlation_id,
                "operation": operation,
                "outcome": outcome,
                "timing_ms": timing_ms,
            }
        )

    def _write(self, payload: dict[str, Any]) -> None:
        try:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, default=str) + "\n")
        except OSError as exc:
            raise AuditError("Audit write failed; processing stopped") from exc


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        data = getattr(record, "data", None)
        if isinstance(data, dict):
            payload.update(data)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO", json_output: bool = True) -> logging.Logger:
    logger = logging.getLogger("raul")
    logger.setLevel(level.upper())
    if not logger.handlers:
        handler = logging.StreamHandler()
        if json_output:
            handler.setFormatter(_JsonFormatter())
        else:
            handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger
