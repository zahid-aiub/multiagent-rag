"""Secret / credential leakage validator (Guardrails AI)."""

from __future__ import annotations

from typing import Any

from guardrails.validators import (
    FailResult,
    PassResult,
    ValidationResult,
    Validator,
    register_validator,
)

from app.guardrails.patterns import mask_secrets


@register_validator(name="local/secret-leakage", data_type="string")
class SecretLeakageValidator(Validator):
    def _validate(self, value: Any, metadata: dict[str, Any]) -> ValidationResult:
        masked, findings = mask_secrets(str(value))
        if findings:
            kinds = sorted({f.kind for f in findings})
            return FailResult(
                error_message=f"Secret or credential leakage detected ({', '.join(kinds)})",
                fix_value=masked,
                metadata={"kinds": kinds, "count": len(findings)},
            )
        return PassResult()
