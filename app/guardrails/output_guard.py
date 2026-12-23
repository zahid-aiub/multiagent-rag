"""Output guardrail pipeline powered by Guardrails AI + groundedness & schema checks.

Checks:
1. Secret / credential leakage detection -> redacted via Guardrails AI FIX
2. PII leakage detection -> redacted via Guardrails AI FIX
3. Unsafe / destructive command detection -> safety warnings attached
4. Groundedness & citation integrity check -> strips/flags invalid citations, optional LLM judge
5. Response payload schema validation
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from guardrails import Guard, OnFailAction
from pydantic import BaseModel, Field

from app.config import Settings
from app.guardrails.validators.groundedness import check_groundedness
from app.guardrails.validators.pii import PIIDetectorValidator
from app.guardrails.validators.secrets import SecretLeakageValidator
from app.guardrails.validators.unsafe_commands import UnsafeCommandValidator, detect_unsafe_commands
from app.llm.usage import UsageRecord
from app.observability.logging import get_logger
from app.observability.tracing import trace_span
from app.rag.citations import Citation

log = get_logger(__name__)


class _ValidatedOutputSchema(BaseModel):
    answer: str = Field(..., min_length=1)
    citations: list[Citation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


@dataclass
class OutputGuardResult:
    sanitized_answer: str
    citations: list[Citation]
    warnings: list[str] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    usage: list[UsageRecord] = field(default_factory=list)
    groundedness_score: float | None = None


class OutputGuard:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._redaction_guard = Guard().use(
            SecretLeakageValidator(on_fail=OnFailAction.FIX),
            PIIDetectorValidator(on_fail=OnFailAction.FIX),
        )
        self._unsafe_guard = Guard().use(UnsafeCommandValidator(on_fail=OnFailAction.NOOP))

    async def check(
        self,
        answer: str,
        citations: list[Citation],
        contexts: list[str],
        *,
        found_relevant: bool,
    ) -> OutputGuardResult:
        with trace_span(
            "guardrail.output",
            as_type="guardrail",
            input={"chars": len(answer), "citations": len(citations)},
        ) as span:
            events: list[dict[str, Any]] = []
            warnings: list[str] = []
            sanitized = answer.strip() or "I could not generate a response."

            # 1 & 2. Redact leaked secrets and PII
            redact_outcome = self._redaction_guard.validate(sanitized)
            fixed = str(redact_outcome.validated_output or sanitized)
            if fixed != sanitized:
                sanitized = fixed
                events.append({"guard": "output.redaction", "outcome": "redacted"})
                warnings.append(
                    "Sensitive values (secrets or PII) were redacted from the response."
                )
                log.warning("output_sensitive_redacted")

            # 3. Unsafe / destructive commands
            unsafe_outcome = self._unsafe_guard.validate(sanitized)
            if not unsafe_outcome.validation_passed:
                hits = detect_unsafe_commands(sanitized)
                cmd_warnings = [w for _, w in hits]
                warnings.extend(cmd_warnings)
                events.append(
                    {
                        "guard": "output.unsafe_commands",
                        "outcome": "warned",
                        "rules": [n for n, _ in hits],
                    }
                )
                log.info("output_unsafe_command_warned", rules=[n for n, _ in hits])

            # 4. Groundedness and citation integrity
            g_report = await check_groundedness(
                sanitized, citations, contexts, self.settings, found_relevant=found_relevant
            )
            warnings.extend(g_report.warnings)
            if g_report.invalid_citations or (
                g_report.score is not None and g_report.score < self.settings.groundedness_threshold
            ):
                events.append(
                    {
                        "guard": "output.groundedness",
                        "outcome": "warned",
                        "score": g_report.score,
                        "invalid_citations": g_report.invalid_citations,
                    }
                )

            # 5. Response schema validation
            validated = _ValidatedOutputSchema(
                answer=sanitized, citations=citations, warnings=list(dict.fromkeys(warnings))
            )

            span.update(
                output={
                    "events": events,
                    "warnings": len(validated.warnings),
                    "groundedness_score": g_report.score,
                }
            )
            return OutputGuardResult(
                sanitized_answer=validated.answer,
                citations=validated.citations,
                warnings=validated.warnings,
                events=events,
                usage=g_report.usage,
                groundedness_score=g_report.score,
            )
