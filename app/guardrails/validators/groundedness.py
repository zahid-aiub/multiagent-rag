"""Groundedness and citation integrity validator."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.config import Settings
from app.llm.factory import get_chat_model
from app.llm.usage import UsageRecord, record_from_message
from app.observability.logging import get_logger
from app.observability.tracing import get_langchain_callbacks
from app.rag.citations import Citation, cited_ids

log = get_logger(__name__)


class GroundednessVerdict(BaseModel):
    score: float = Field(..., ge=0.0, le=1.0, description="1.0 = fully grounded in contexts")
    unsupported_claims: list[str] = Field(default_factory=list)
    reason: str = ""


class GroundednessReport(BaseModel):
    score: float | None = None
    invalid_citations: list[int] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    usage: list[UsageRecord] = Field(default_factory=list)


_JUDGE_PROMPT = """You are a strict RAG groundedness judge.
Given the retrieved reference contexts and a generated answer, rate how faithfully the factual
claims in the answer are supported by the contexts (ignore sections explicitly labelled
"General knowledge (not from the knowledge base)").
Return a score between 0.0 (unsupported / hallucinated) and 1.0 (fully grounded)."""


async def check_groundedness(
    answer: str,
    citations: list[Citation],
    contexts: list[str],
    settings: Settings,
    *,
    found_relevant: bool,
) -> GroundednessReport:
    report = GroundednessReport()
    valid_ids = {c.id for c in citations}
    used_ids = cited_ids(answer)
    invalid = sorted(used_ids - valid_ids)
    if invalid:
        report.invalid_citations = invalid
        report.warnings.append(
            f"Answer referenced non-existent citation id(s): {invalid}."
        )

    if not settings.groundedness_check_enabled or not found_relevant or not contexts:
        return report

    model_id = settings.effective_judge_model
    try:
        llm = get_chat_model(model_id, temperature=0.0, settings=settings)
        judge = llm.with_structured_output(GroundednessVerdict, include_raw=True)
        ctx_text = "\n\n---\n\n".join(c[:1200] for c in contexts[:6])
        raw_resp = await judge.ainvoke(
            [
                SystemMessage(content=_JUDGE_PROMPT),
                HumanMessage(content=f"Contexts:\n{ctx_text}\n\nAnswer:\n{answer}"),
            ],
            config={"callbacks": get_langchain_callbacks()},
        )
        parsed = raw_resp.get("parsed") if isinstance(raw_resp, dict) else raw_resp
        raw_msg = raw_resp.get("raw") if isinstance(raw_resp, dict) else None
        if isinstance(raw_msg, AIMessage):
            report.usage.append(
                record_from_message(
                    "guardrail.groundedness", raw_msg, model_id, settings.model_pricing
                )
            )
        if isinstance(parsed, GroundednessVerdict):
            report.score = round(parsed.score, 3)
            if parsed.score < settings.groundedness_threshold:
                report.warnings.append(
                    f"Low groundedness score ({parsed.score:.2f} < "
                    f"{settings.groundedness_threshold:.2f}): verify against cited sources."
                )
    except Exception as exc:
        log.warning("groundedness_judge_failed", error=str(exc))

    return report
