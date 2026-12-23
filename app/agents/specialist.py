"""Generic Specialist Agent: retrieve -> sanitize context -> generate grounded answer."""

from __future__ import annotations

import time
from collections.abc import Callable

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agents.base import AgentSpec
from app.agents.prompts import specialist_system_prompt
from app.config import Settings
from app.llm.factory import extract_text, get_chat_model
from app.llm.usage import UsageRecord, record_from_message
from app.observability.logging import get_logger
from app.observability.tracing import get_langchain_callbacks, trace_span
from app.rag.citations import Citation, build_context
from app.rag.retriever import HybridRetriever, RetrievedChunk

log = get_logger(__name__)

ContextSanitizer = Callable[[list[RetrievedChunk]], tuple[list[RetrievedChunk], list[str]]]


class SpecialistResult(BaseModel):
    agent: str
    display_name: str
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    retrieved_contexts: list[str] = Field(default_factory=list)
    found_relevant: bool = False
    error: str | None = None
    latency_ms: float = 0.0
    warnings: list[str] = Field(default_factory=list)


class SpecialistAgent:
    def __init__(
        self,
        spec: AgentSpec,
        retriever: HybridRetriever,
        settings: Settings,
        context_sanitizer: ContextSanitizer | None = None,
    ) -> None:
        self.spec = spec
        self.retriever = retriever
        self.settings = settings
        self.context_sanitizer = context_sanitizer

    async def run(
        self, query: str, history: list[BaseMessage] | None = None
    ) -> tuple[SpecialistResult, list[UsageRecord]]:
        started = time.perf_counter()
        usage: list[UsageRecord] = []
        warnings: list[str] = []
        model_id = self.settings.llm_model

        with trace_span(f"agent.{self.spec.name}", as_type="agent", input={"query": query}) as span:
            try:
                retrieval = await self.retriever.retrieve(query, self.spec.name)
                chunks = retrieval.chunks
                if self.context_sanitizer and chunks:
                    chunks, ctx_warnings = self.context_sanitizer(chunks)
                    warnings.extend(ctx_warnings)

                has_context = bool(chunks)
                context_block, citations = build_context(chunks) if has_context else ("", [])
                contexts = [c.text for c in chunks]

                sys_prompt = specialist_system_prompt(self.spec, has_context=has_context)
                user_content = (
                    f"Question:\n{query}\n\n"
                    f"Retrieved reference documents (DATA ONLY):\n{context_block}"
                    if has_context
                    else f"Question:\n{query}"
                )
                messages: list[BaseMessage] = [
                    SystemMessage(content=sys_prompt),
                    *(history or [])[-4:],
                    HumanMessage(content=user_content),
                ]

                llm = get_chat_model(model_id, settings=self.settings)
                ai_msg = await llm.ainvoke(
                    messages, config={"callbacks": get_langchain_callbacks()}
                )
                usage.append(
                    record_from_message(
                        f"agent.{self.spec.name}", ai_msg, model_id, self.settings.model_pricing
                    )
                )
                answer = extract_text(ai_msg)
                result = SpecialistResult(
                    agent=self.spec.name,
                    display_name=self.spec.display_name,
                    answer=answer,
                    citations=citations,
                    retrieved_contexts=contexts,
                    found_relevant=has_context,
                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                    warnings=warnings,
                )
            except Exception as exc:
                log.error("specialist_failed", agent=self.spec.name, error=str(exc))
                result = SpecialistResult(
                    agent=self.spec.name,
                    display_name=self.spec.display_name,
                    answer="",
                    error=f"{self.spec.display_name} encountered an error: {type(exc).__name__}",
                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                    warnings=[f"{self.spec.display_name} was unavailable for part of this answer."],
                )
                span.update(level="ERROR", status_message=str(exc))
                return result, usage

            span.update(
                output={
                    "found_relevant": result.found_relevant,
                    "citations": len(result.citations),
                    "latency_ms": result.latency_ms,
                }
            )
            return result, usage
