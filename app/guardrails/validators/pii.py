"""PII detection and masking validator (Guardrails AI)."""

from __future__ import annotations

from typing import Any

from guardrails.validators import (
    FailResult,
    PassResult,
    ValidationResult,
    Validator,
    register_validator,
)

from app.guardrails.patterns import mask_pii


@register_validator(name="local/pii-detector", data_type="string")
class PIIDetectorValidator(Validator):
    def _validate(self, value: Any, metadata: dict[str, Any]) -> ValidationResult:
        masked, findings = mask_pii(str(value))
        if findings:
            kinds = sorted({f.kind for f in findings})
            return FailResult(
                error_message=f"PII detected ({', '.join(kinds)})",
                fix_value=masked,
                metadata={"kinds": kinds, "count": len(findings)},
            )
        return PassResult()
