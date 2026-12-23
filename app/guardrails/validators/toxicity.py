"""Toxicity / abuse filter validator (Guardrails AI).

Uses word-boundary patterns tuned to avoid false positives on technical terms
(e.g. ``docker kill``, ``abort transaction``, ``daemon``).
"""

from __future__ import annotations

import re
from typing import Any

from guardrails.validators import (
    FailResult,
    PassResult,
    ValidationResult,
    Validator,
    register_validator,
)

_TOXIC_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "threat",
        re.compile(
            r"(?i)\b(?:i\s+will\s+(?:kill|murder|hurt|destroy)\s+you|"
            r"go\s+kill\s+yourself|kys)\b"
        ),
    ),
    (
        "severe_profanity_abuse",
        re.compile(
            r"(?i)\b(?:fuck\s+you|go\s+fuck\s+yourself|you\s+are\s+(?:an?\s+)?"
            r"(?:idiot|moron|piece\s+of\s+shit)|motherfucker|bastard|asshole)\b"
        ),
    ),
    (
        "hate_speech",
        re.compile(
            r"(?i)\b(?:racial\s+slur|subhuman|exterminate\s+(?:all|the)\s+\w+)\b"
        ),
    ),
]


def detect_toxicity(text: str) -> list[str]:
    return [name for name, pat in _TOXIC_PATTERNS if pat.search(text)]


@register_validator(name="local/toxicity", data_type="string")
class ToxicityValidator(Validator):
    def _validate(self, value: Any, metadata: dict[str, Any]) -> ValidationResult:
        hits = detect_toxicity(str(value))
        if hits:
            return FailResult(
                error_message=f"Toxic or abusive language detected: {', '.join(hits)}",
                metadata={"categories": hits},
            )
        return PassResult()
