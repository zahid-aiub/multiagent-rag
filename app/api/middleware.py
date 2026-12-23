"""HTTP middleware: trace_id binding, latency logging, global error handling."""

from __future__ import annotations

import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.observability.context import (
    get_trace_id,
    is_valid_trace_id,
    new_trace_id,
    set_session_id,
    set_trace_id,
    trace_id_from_traceparent,
)
from app.observability.logging import get_logger

log = get_logger(__name__)


class TraceContextMiddleware(BaseHTTPMiddleware):
    """Ensure every request has a W3C trace_id bound to logs and returned in X-Trace-Id."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("x-trace-id")
        if is_valid_trace_id(incoming):
            trace_id = incoming.lower()  # type: ignore[union-attr]
        else:
            trace_id = (
                trace_id_from_traceparent(request.headers.get("traceparent")) or new_trace_id()
            )

        set_trace_id(trace_id)
        set_session_id(None)
        request.state.trace_id = trace_id
        started = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception as exc:
            elapsed = round((time.perf_counter() - started) * 1000, 1)
            log.error(
                "http_unhandled_error",
                method=request.method,
                path=request.url.path,
                latency_ms=elapsed,
                error=f"{type(exc).__name__}: {exc}",
            )
            return JSONResponse(
                status_code=500,
                content={
                    "error": "internal_server_error",
                    "detail": "An unexpected error occurred while processing your request.",
                    "trace_id": trace_id,
                },
                headers={"X-Trace-Id": trace_id},
            )

        elapsed = round((time.perf_counter() - started) * 1000, 1)
        response.headers["X-Trace-Id"] = trace_id
        if request.url.path not in {"/health", "/ready"}:
            log.info(
                "http_request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                latency_ms=elapsed,
            )
        return response


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(TimeoutError)
    async def _timeout_handler(request: Request, _exc: TimeoutError) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", None) or get_trace_id() or new_trace_id()
        return JSONResponse(
            status_code=504,
            content={
                "error": "request_timeout",
                "detail": "The request timed out while waiting for downstream services.",
                "trace_id": trace_id,
            },
            headers={"X-Trace-Id": trace_id},
        )
