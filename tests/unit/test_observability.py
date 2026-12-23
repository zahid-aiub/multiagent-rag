from __future__ import annotations

import json
import logging
from pathlib import Path

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.config import Settings
from app.observability import tracing
from app.observability.context import (
    is_valid_trace_id,
    new_trace_id,
    set_session_id,
    set_trace_id,
    trace_id_from_traceparent,
)
from app.observability.logging import configure_logging, get_logger


def test_trace_id_helpers() -> None:
    tid = new_trace_id()
    assert is_valid_trace_id(tid)
    assert not is_valid_trace_id("0" * 32)
    assert not is_valid_trace_id("not-a-trace-id")
    tp = f"00-{tid}-0123456789abcdef-01"
    assert trace_id_from_traceparent(tp) == tid


def test_json_logging_includes_trace_id_and_redacts_secrets_and_pii(
    settings: Settings, tmp_path: Path
) -> None:
    settings.log_dir = tmp_path / "logs"
    settings.log_json = True
    settings.log_max_bytes = 1024
    settings.log_backup_count = 2
    configure_logging(settings, to_file=True)

    tid = new_trace_id()
    set_trace_id(tid)
    set_session_id("sess-obs-1")

    log = get_logger("test.obs")
    log.info(
        "user_event",
        email="secret.user@example.com",
        api_key="sk-proj-verysecretkey1234567890123456",
        conn="postgres://admin:RealPass99@db:5432/app",
        note="contact alice@corp.org",
    )

    for h in logging.getLogger().handlers:
        h.flush()

    log_file = settings.log_dir / settings.log_file
    assert log_file.exists()
    lines = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line]
    entry = next(e for e in lines if e.get("event") == "user_event")

    assert entry["trace_id"] == tid
    assert entry["session_id"] == "sess-obs-1"
    assert entry["api_key"] == "***"
    assert "secret.user@example.com" not in json.dumps(entry)
    assert "RealPass99" not in json.dumps(entry)
    assert "alice@corp.org" not in json.dumps(entry)
    assert "[REDACTED_EMAIL]" in entry["note"]


def test_log_rotation_creates_backup_files(settings: Settings, tmp_path: Path) -> None:
    settings.log_dir = tmp_path / "rot_logs"
    settings.log_max_bytes = 500
    settings.log_backup_count = 2
    configure_logging(settings, to_file=True)

    log = get_logger("test.rot")
    for i in range(40):
        log.info("rotation_event", idx=i, payload="x" * 80)

    for h in logging.getLogger().handlers:
        h.flush()

    files = sorted(p.name for p in settings.log_dir.iterdir())
    assert "app.log" in files
    assert "app.log.1" in files


def test_otel_request_trace_pins_trace_id() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    orig_provider = tracing._provider
    tracing._provider = provider
    # Use local tracer directly via monkeypatched get_tracer
    orig_get_tracer = trace.get_tracer
    trace.get_tracer = provider.get_tracer  # type: ignore[assignment]
    try:
        tid = new_trace_id()
        with (
            tracing.request_trace(tid, session_id="s-otel", name="chat_request"),
            tracing.trace_span("manager.route", as_type="chain", input={"q": "hi"}) as sp,
        ):
            sp.update(output={"agents": ["java"]})

        spans = exporter.get_finished_spans()
        assert len(spans) == 2
        assert all(format(s.context.trace_id, "032x") == tid for s in spans)
        assert {s.name for s in spans} == {"chat_request", "manager.route"}
    finally:
        trace.get_tracer = orig_get_tracer  # type: ignore[assignment]
        tracing._provider = orig_provider
        provider.shutdown()
