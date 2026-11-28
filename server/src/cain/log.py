"""Structured logging (ARCHITECTURE §2): one JSON object per line to stderr.

Usage: ``log = cain.log.get("jobs.queue")`` then
``log.info("claimed", extra={"job_id": 1})`` — the ``extra`` keys appear in the JSON line.
Never log secrets or full article bodies.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

__all__ = ["get"]

# Attributes logging puts on every record; everything else on the record is user `extra`.
_RESERVED = {
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "message",
    "module",
    "msecs",
    "msg",
    "name",
    "pathname",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "taskName",
    "thread",
    "threadName",
}


class _StderrHandler(logging.Handler):
    """Writes through ``sys.stderr`` at emit time (so test capture tools see the lines)."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            sys.stderr.write(self.format(record) + "\n")
            self.flush()
        except Exception:  # noqa: BLE001 - logging must never take the process down
            self.handleError(record)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        obj: dict = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and key not in obj:
                obj[key] = value
        if record.exc_info:
            obj["exc"] = self.formatException(record.exc_info)
        if record.stack_info:
            obj["stack"] = self.formatStack(record.stack_info)
        return json.dumps(obj, default=str, ensure_ascii=False)


_configured = False


def _configure_once() -> None:
    global _configured
    root = logging.getLogger("cain")
    if _configured and any(isinstance(h, _StderrHandler) for h in root.handlers):
        return
    if not any(isinstance(h, _StderrHandler) for h in root.handlers):
        handler = _StderrHandler()
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
    if root.level == logging.NOTSET or root.level > logging.INFO:
        root.setLevel(logging.INFO)
    _configured = True


def get(name: str) -> logging.Logger:
    """Logger under the ``cain.`` tree emitting JSON lines (configured once, idempotent)."""
    _configure_once()
    full = name if name == "cain" or name.startswith("cain.") else f"cain.{name}"
    return logging.getLogger(full)
