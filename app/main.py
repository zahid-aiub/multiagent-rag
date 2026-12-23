"""FastAPI application factory and lifespan management."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.api.middleware import TraceContextMiddleware, register_exception_handlers
from app.api.routes_admin import router as admin_router
from app.api.routes_chat import router as chat_router
from app.config import Settings, get_settings
from app.graph.builder import build_graph
from app.graph.memory import create_checkpointer
from app.observability.logging import configure_logging, get_logger
from app.observability.tracing import setup_tracing, shutdown_tracing
from app.services import Services, build_services

log = get_logger(__name__)


def _build_default_guards(settings: Settings) -> tuple[Any, Any, Any]:
    """Import guardrail modules lazily so phases remain cleanly decoupled."""
    try:
        from app.guardrails.context_guard import sanitize_retrieved_chunks
        from app.guardrails.input_guard import InputGuard
        from app.guardrails.output_guard import OutputGuard

        return InputGuard(settings), sanitize_retrieved_chunks, OutputGuard(settings)
    except ImportError:
        return None, None, None


def create_app(
    settings: Settings | None = None,
    *,
    services: Services | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    enable_guards: bool = True,
) -> FastAPI:
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(cfg, to_file=cfg.environment != "test")
        setup_tracing(cfg)
        owns_services = services is None
        svc = services or build_services(cfg)
        in_guard, ctx_sanitizer, out_guard = (
            _build_default_guards(cfg) if enable_guards else (None, None, None)
        )

        app.state.settings = cfg
        app.state.services = svc

        if checkpointer is not None:
            app.state.checkpointer = checkpointer
            app.state.graph = build_graph(
                svc,
                checkpointer=checkpointer,
                input_guard=in_guard,
                context_sanitizer=ctx_sanitizer,
                output_guard=out_guard,
            )
            log.info("api_started", agents=svc.registry.names(), env=cfg.environment)
            try:
                yield
            finally:
                if owns_services:
                    await svc.aclose()
                shutdown_tracing()
        else:
            async with create_checkpointer(cfg) as saver:
                app.state.checkpointer = saver
                app.state.graph = build_graph(
                    svc,
                    checkpointer=saver,
                    input_guard=in_guard,
                    context_sanitizer=ctx_sanitizer,
                    output_guard=out_guard,
                )
                log.info("api_started", agents=svc.registry.names(), env=cfg.environment)
                try:
                    yield
                finally:
                    if owns_services:
                        await svc.aclose()
                    shutdown_tracing()

    app = FastAPI(
        title="Multi-Agent RAG Technical Assistant",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(TraceContextMiddleware)
    register_exception_handlers(app)
    app.include_router(admin_router)
    app.include_router(chat_router)
    return app


app = create_app()
