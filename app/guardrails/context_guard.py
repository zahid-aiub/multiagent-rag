"""Context guardrail: treat retrieved documents strictly as untrusted data.

Scans each retrieved chunk for embedded prompt-injection patterns and
neutralizes suspicious lines before the chunk is passed to the LLM.
"""

from __future__ import annotations

from dataclasses import replace

from app.guardrails.validators.injection import INJECTION_PATTERNS, detect_injection
from app.observability.logging import get_logger
from app.observability.tracing import trace_span
from app.rag.retriever import RetrievedChunk

log = get_logger(__name__)


def sanitize_retrieved_chunks(
    chunks: list[RetrievedChunk],
) -> tuple[list[RetrievedChunk], list[str]]:
    cleaned: list[RetrievedChunk] = []
    warnings: list[str] = []
    flagged_sources: list[str] = []

    with trace_span(
        "guardrail.context", as_type="guardrail", input={"chunks": len(chunks)}
    ) as span:
        for chunk in chunks:
            hits = detect_injection(chunk.text)
            if not hits:
                cleaned.append(chunk)
                continue
            flagged_sources.append(chunk.source)
            safe_lines: list[str] = []
            for line in chunk.text.splitlines():
                if any(pat.search(line) for _, pat in INJECTION_PATTERNS):
                    safe_lines.append("[FILTERED_SUSPICIOUS_INSTRUCTION]")
                else:
                    safe_lines.append(line)
            cleaned.append(replace(chunk, text="\n".join(safe_lines)))

        if flagged_sources:
            unique = sorted(set(flagged_sources))
            log.warning("context_injection_filtered", sources=unique)
            warnings.append(
                f"Filtered instruction-like text from retrieved document(s): {', '.join(unique)}."
            )
        span.update(output={"flagged": len(flagged_sources)})
    return cleaned, warnings
