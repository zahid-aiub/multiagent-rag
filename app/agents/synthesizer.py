"""Synthesizes answers from multiple specialists into one cohesive response."""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.prompts import SYNTHESIZER_SYSTEM_PROMPT
from app.agents.specialist import SpecialistResult
from app.config import Settings
from app.llm.factory import extract_text, get_chat_model
from app.llm.usage import UsageRecord, record_from_message
from app.observability.logging import get_logger
from app.observability.tracing import get_langchain_callbacks, trace_span
from app.rag.citations import Citation, remap_citations

log = get_logger(__name__)


def _renumber(results: list[SpecialistResult]) -> tuple[list[tuple[str, str]], list[Citation]]:
    """Assign globally unique [1..N] citation ids across all specialist results."""
    sections: list[tuple[str, str]] = []
    merged_citations: list[Citation] = []
    next_id = 1
    for res in results:
        if res.error or not res.answer:
            continue
        mapping: dict[int, int] = {}
        for cit in res.citations:
            mapping[cit.id] = next_id
            merged_citations.append(cit.model_copy(update={"id": next_id}))
            next_id += 1
        sections.append((res.display_name, remap_citations(res.answer, mapping)))
    return sections, merged_citations


class AnswerSynthesizer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def merge(
        self, query: str, results: list[SpecialistResult]
    ) -> tuple[str, list[Citation], list[UsageRecord]]:
        sections, citations = _renumber(results)
        if not sections:
            return (
                "I was unable to generate an answer because the specialist agents failed. "
                "Please try again.",
                [],
                [],
            )
        if len(sections) == 1:
            return sections[0][1], citations, []

        draft = "\n\n".join(f"## {name}\n{body}" for name, body in sections)
        model_id = self.settings.llm_model
        usage: list[UsageRecord] = []

        with trace_span("synthesizer.merge", as_type="chain",
                        input={"agents": [r.agent for r in results]}) as span:
            try:
                llm = get_chat_model(model_id, settings=self.settings)
                ai_msg = await llm.ainvoke(
                    [
                        SystemMessage(content=SYNTHESIZER_SYSTEM_PROMPT),
                        HumanMessage(
                            content=f"User question:\n{query}\n\nSpecialist drafts:\n{draft}"
                        ),
                    ],
                    config={"callbacks": get_langchain_callbacks()},
                )
                usage.append(
                    record_from_message(
                        "synthesizer.merge", ai_msg, model_id, self.settings.model_pricing
                    )
                )
                merged = extract_text(ai_msg) or draft
            except Exception as exc:
                log.warning("synthesizer_fallback", error=str(exc))
                merged = draft
            span.update(output={"answer_chars": len(merged), "citations": len(citations)})
            return merged, citations, usage
