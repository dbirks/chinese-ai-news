"""Structured logging (ARCHITECTURE §2): one JSON object per line to stderr.

Usage: ``log = cain.log.get("jobs.queue")`` then
``log.info("claimed", extra={"job_id": 1})`` — the ``extra`` keys appear in the JSON line.
Never log secrets or full article bodies — and the formatter enforces it as far as it can: values
under a credential-shaped key are replaced with ``[redacted]``, and bearer tokens, ``Cookie`` /
``Authorization`` headers and ``?token=…`` query strings are masked wherever they turn up in a
string (SEC: a pasted request line must not leak the admin session).
"""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime

__all__ = ["MASK", "get", "redact", "redact_text", "sensitive_key"]

MASK = "[redacted]"
# Maximum length of a logged string; a runaway value must not fill the disk.
MAX_STRING_CHARS = 4096

# Keys whose value is a credential, whatever it looks like.
SENSITIVE_KEYS = frozenset({
    "authorization", "proxy_authorization", "cookie", "set_cookie", "password", "passwd",
    "passphrase", "secret", "token", "access_token", "refresh_token", "id_token", "api_key",
    "apikey", "admin_token", "csrf", "session", "session_id", "session_secret", "llm_api_key",
    "database_url", "dsn", "conninfo", "private_key", "credentials",
})
# … and any key merely containing one of these fragments (client_hash, job_id and friends stay).
SENSITIVE_KEY_PARTS = (
    "token", "secret", "password", "passwd", "passphrase", "cookie", "authorization",
    "api_key", "apikey", "credential", "private_key",
)

_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Authorization: Bearer eyJhbGciOi…  /  Basic c2VjcmV0
    (re.compile(r"(?i)\b(bearer|basic|digest)\s+[a-z0-9._~+/=\-]{4,}"), r"\1 " + MASK),
    # A whole header value, e.g. "cookie: cain_admin=abc; theme=dark"
    (re.compile(r"(?i)\b(authorization|proxy-authorization|cookie|set-cookie|x-csrf|x-api-key)"
               r"\b\s*[:=]\s*[^\r\n]{1,500}"), r"\1: " + MASK),
    # token=…, secret: "…", api_key='…', access_token=… — query strings and key/value pairs
    (re.compile("(?i)\\b[a-z0-9]*(?:token|secret|password|passwd|api[_-]?key|access[_-]?key"
                "|session[_-]?id)[a-z0-9]*\\b\\s*[:=]\\s*"
                "(?:\"[^\"\\r\\n]{1,300}\"|'[^'\\r\\n]{1,300}'|[^\\s,;&()'\"]{1,300})"), MASK),
)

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
            "msg": redact_text(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and key not in obj:
                obj[key] = redact(value, key=key)
        if record.exc_info:
            obj["exc"] = redact_text(self.formatException(record.exc_info))
        if record.stack_info:
            obj["stack"] = redact_text(self.formatStack(record.stack_info))
        return json.dumps(obj, default=str, ensure_ascii=False)


def sensitive_key(key: object) -> bool:
    """True for a dict key / logging extra name that names a credential."""
    name = str(key).lower().replace("_", "-")
    return name in {k.replace("_", "-") for k in SENSITIVE_KEYS} or any(
        part in name for part in SENSITIVE_KEY_PARTS)


def redact_text(value: str) -> str:
    """Mask credentials inside free text (messages, URLs, exception text) and bound its size."""
    for pattern, replacement in _REDACTIONS:
        value = pattern.sub(replacement, value)
    if len(value) > MAX_STRING_CHARS:
        value = value[:MAX_STRING_CHARS] + "… (truncated)"
    return value


def redact(value: object, *, key: object | None = None) -> object:
    """Redact a logged value: credential keys vanish, strings are scanned, containers recurse."""
    if key is not None and sensitive_key(key):
        return MASK
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {str(k): redact(v, key=k) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact_text(str(value))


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
