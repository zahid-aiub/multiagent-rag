"""Chat and session management endpoints."""

from __future__ import annotations

import asyncio
import time
import uuid

from fastapi import APIRouter, HTTPException, Request

from app.api.schemas import ChatRequest, ChatResponse
from app.llm.usage import summarize_usage
from app.observability.context import get_trace_id, new_trace_id, set_session_id
from app.observability.logging import get_logger
from app.observability.tracing import flush, request_trace

log = get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
    trace_id = getattr(request.state, "trace_id", None) or get_trace_id() or new_trace_id()
    session_id = payload.session_id or f"sess-{uuid.uuid4().hex[:12]}"
    set_session_id(session_id)

    settings = request.app.state.settings
    graph = request.app.state.graph
    started = time.perf_counter()

    with request_trace(
        trace_id,
        session_id=session_id,
        name="chat_request",
        input={"message": payload.message},
        metadata={"session_id": session_id},
    ) as root_span:
        try:
            async with asyncio.timeout(settings.request_timeout_s):
                state = await graph.ainvoke(
                    {
                        "trace_id": trace_id,
                        "session_id": session_id,
                        "raw_query": payload.message,
                    },
                    config={
                        "configurable": {"thread_id": session_id},
                        "recursion_limit": max(15, settings.max_handoffs * 5 + 10),
                    },
                )
        except TimeoutError:
            log.error("chat_timeout", session_id=session_id, timeout_s=settings.request_timeout_s)
            root_span.update(level="ERROR", status_message="Request timed out")
            raise

        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        usage = summarize_usage(list(state.get("usage_records") or []))
        action = state.get("action") or "out_of_scope"
        agents = list(state.get("selected_agents") or [])
        citations = list(state.get("citations") or [])
        warnings = list(dict.fromkeys(state.get("warnings") or []))
        timings = dict(state.get("timings_ms") or {})

        response = ChatResponse(
            answer=state.get("final_answer") or "",
            session_id=session_id,
            trace_id=trace_id,
            action=action,
            agents=agents,
            citations=citations,
            warnings=warnings,
            usage=usage,
            latency_ms=latency_ms,
            timings_ms=timings,
        )
        root_span.update(
            output={
                "action": response.action,
                "agents": response.agents,
                "citations": len(response.citations),
                "warnings": response.warnings,
                "latency_ms": latency_ms,
                "total_tokens": usage.total_tokens,
                "cost_usd": usage.cost_usd,
            }
        )

    flush()
    log.info(
        "chat_completed",
        action=response.action,
        agents=response.agents,
        citations=len(response.citations),
        warnings=len(response.warnings),
        total_tokens=usage.total_tokens,
        cost_usd=usage.cost_usd,
        latency_ms=latency_ms,
    )
    return response


@router.delete("/sessions/{session_id}", status_code=204)
async def reset_session(session_id: str, request: Request) -> None:
    checkpointer = getattr(request.app.state, "checkpointer", None)
    if checkpointer is None:
        raise HTTPException(status_code=404, detail="Session storage not configured")
    if hasattr(checkpointer, "adelete_thread"):
        await checkpointer.adelete_thread(session_id)
    elif hasattr(checkpointer, "delete_thread"):
        checkpointer.delete_thread(session_id)
    log.info("session_reset", session_id=session_id)
