"""Tracing: OpenTelemetry + Langfuse.

* A single OTel ``TracerProvider`` is configured (optionally exporting via OTLP
  or to the console). Langfuse (OTel-native SDK) is attached to the same
  provider, so every span goes to Langfuse *and* to any OTLP backend.
* ``request_trace`` forces the request's ``trace_id`` onto the OTel context so
  logs, OTel spans and Langfuse traces all share the same id.
* ``trace_span`` creates typed child observations (guardrail, retriever, agent,
  chain, tool...) and works whether or not Langfuse is configured.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.trace import NonRecordingSpan, SpanContext, Status, StatusCode, TraceFlags

from app.config import Settings
from app.observability.logging import _redact_value, get_logger

log = get_logger(__name__)

_langfuse: Any | None = None
_provider: TracerProvider | None = None
_TRACER_NAME = "multi-agent-rag"
_MAX_ATTR = 4000


def _mask(data: Any = None, **kwargs: Any) -> Any:
    """Langfuse mask hook: strip secrets/PII from anything exported."""
    if data is None and "data" in kwargs:
        data = kwargs["data"]
    return _redact_value(data)


def setup_tracing(settings: Settings) -> None:
    global _langfuse, _provider
    if _provider is not None:
        return
    provider = TracerProvider(resource=Resource.create({
        "service.name": settings.service_name,
        "deployment.environment": settings.environment,
    }))
    if settings.otel_exporter_otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/")
        if not endpoint.endswith("/v1/traces"):
            endpoint += "/v1/traces"
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    if settings.otel_console_export:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(provider)
    _provider = provider

    if settings.langfuse_enabled:
        try:
            from langfuse import Langfuse

            _langfuse = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key.get_secret_value()  # type: ignore[union-attr]
                if settings.langfuse_secret_key else None,
                host=settings.langfuse_host,
                environment=settings.environment,
                tracer_provider=provider,
                mask=_mask,
            )
            log.info("langfuse_enabled", host=settings.langfuse_host)
        except Exception as exc:  # never fail the app because of tracing
            _langfuse = None
            log.error("langfuse_init_failed", error=str(exc))
    else:
        log.info("langfuse_disabled", reason="LANGFUSE_PUBLIC_KEY/SECRET_KEY not set")


def shutdown_tracing() -> None:
    global _langfuse, _provider
    try:
        if _langfuse is not None:
            _langfuse.flush()
            _langfuse.shutdown()
        if _provider is not None:
            _provider.shutdown()
    except Exception as exc:
        log.warning("tracing_shutdown_error", error=str(exc))
    finally:
        _langfuse = None
        _provider = None


def langfuse_enabled() -> bool:
    return _langfuse is not None


def flush() -> None:
    if _langfuse is not None:
        _langfuse.flush()


def get_langchain_callbacks() -> list[Any]:
    """LangChain callback handlers that record LLM calls (tokens, latency) in Langfuse."""
    if _langfuse is None:
        return []
    from langfuse.langchain import CallbackHandler

    return [CallbackHandler()]


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    try:
        json.dumps(value)
        return value
    except TypeError:
        return json.loads(json.dumps(value, default=str))


class SpanHandle:
    """Uniform update API over a Langfuse observation or a raw OTel span."""

    def __init__(self, lf_obs: Any | None = None, otel_span: Any | None = None) -> None:
        self._lf = lf_obs
        self._otel = otel_span

    def update(self, *, output: Any = None, metadata: dict[str, Any] | None = None,
               level: str | None = None, status_message: str | None = None,
               **extra: Any) -> None:
        try:
            if self._lf is not None:
                kwargs: dict[str, Any] = {}
                if output is not None:
                    kwargs["output"] = _jsonable(output)
                if metadata:
                    kwargs["metadata"] = _jsonable(metadata)
                if level:
                    kwargs["level"] = level
                if status_message:
                    kwargs["status_message"] = status_message
                kwargs.update(extra)
                self._lf.update(**kwargs)
            elif self._otel is not None:
                if output is not None:
                    self._otel.set_attribute("output", json.dumps(_mask(output),
                                                                  default=str)[:_MAX_ATTR])
                for k, v in (metadata or {}).items():
                    self._otel.set_attribute(f"metadata.{k}",
                                             json.dumps(_mask(v), default=str)[:_MAX_ATTR])
                if level == "ERROR":
                    self._otel.set_status(Status(StatusCode.ERROR, status_message or ""))
        except Exception as exc:
            log.debug("span_update_failed", error=str(exc))

    @property
    def trace_id(self) -> str | None:
        span = trace.get_current_span()
        ctx = span.get_span_context()
        return format(ctx.trace_id, "032x") if ctx.trace_id else None


@contextmanager
def trace_span(name: str, *, as_type: str = "span", input: Any = None,
               metadata: dict[str, Any] | None = None) -> Iterator[SpanHandle]:
    if _langfuse is not None:
        with _langfuse.start_as_current_observation(
            name=name, as_type=as_type, input=_jsonable(input), metadata=_jsonable(metadata)
        ) as obs:
            handle = SpanHandle(lf_obs=obs)
            try:
                yield handle
            except Exception as exc:
                handle.update(level="ERROR", status_message=f"{type(exc).__name__}: {exc}")
                raise
        return

    tracer = trace.get_tracer(_TRACER_NAME)
    with tracer.start_as_current_span(name) as span:
        span.set_attribute("observation.type", as_type)
        if input is not None:
            span.set_attribute("input", json.dumps(_mask(input), default=str)[:_MAX_ATTR])
        handle = SpanHandle(otel_span=span)
        try:
            yield handle
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise


@contextmanager
def request_trace(trace_id: str, *, session_id: str | None, name: str = "chat_request",
                  input: Any = None, metadata: dict[str, Any] | None = None,
                  tags: list[str] | None = None) -> Iterator[SpanHandle]:
    """Root span of a request, pinned to ``trace_id``."""
    parent = SpanContext(
        trace_id=int(trace_id, 16), span_id=int.from_bytes(secrets.token_bytes(8), "big") or 1,
        is_remote=True, trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    token = otel_context.attach(trace.set_span_in_context(NonRecordingSpan(parent)))
    try:
        if _langfuse is not None:
            from langfuse import propagate_attributes

            attrs_cm: Any = propagate_attributes(
                session_id=session_id, trace_name=name, tags=tags,
                metadata={k: str(v)[:200] for k, v in (metadata or {}).items()},
            )
        else:
            attrs_cm = nullcontext()
        with attrs_cm, trace_span(name, as_type="agent", input=input,
                                  metadata=metadata) as span:
            yield span
    finally:
        otel_context.detach(token)
