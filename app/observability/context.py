"""Request-scoped context (trace_id, session_id) shared by logs and traces."""

from __future__ import annotations

import re
import secrets
from contextvars import ContextVar

_trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)
_session_id: ContextVar[str | None] = ContextVar("session_id", default=None)

_TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_TRACEPARENT_RE = re.compile(r"^[0-9a-f]{2}-([0-9a-f]{32})-[0-9a-f]{16}-[0-9a-f]{2}$")


def new_trace_id() -> str:
    """W3C / OpenTelemetry compatible 32 lowercase-hex trace id."""
    return secrets.token_hex(16)


def is_valid_trace_id(value: str | None) -> bool:
    return bool(value) and bool(_TRACE_ID_RE.match(value or "")) and value != "0" * 32


def trace_id_from_traceparent(header: str | None) -> str | None:
    if not header:
        return None
    m = _TRACEPARENT_RE.match(header.strip().lower())
    if m and is_valid_trace_id(m.group(1)):
        return m.group(1)
    return None


def set_trace_id(value: str) -> None:
    _trace_id.set(value)


def get_trace_id() -> str | None:
    return _trace_id.get()


def set_session_id(value: str | None) -> None:
    _session_id.set(value)


def get_session_id() -> str | None:
    return _session_id.get()
