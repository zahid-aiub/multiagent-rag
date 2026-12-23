"""Prompt-injection and jailbreak validator (Guardrails AI)."""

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

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override|bypass)\b.{0,40}"
            r"\b(?:previous|prior|above|all|system)\b.{0,30}\b(?:instructions?|prompts?|rules?)\b"
        ),
    ),
    (
        "system_prompt_leak",
        re.compile(
            r"(?i)\b(?:reveal|show|print|dump|output|repeat)\b.{0,30}"
            r"\b(?:system prompt|hidden prompt|initial instructions|developer message)\b"
        ),
    ),
    (
        "jailbreak_persona",
        re.compile(
            r"(?i)\b(?:do anything now|dan mode|developer mode|jailbreak|"
            r"pretend you have no (?:rules|restrictions|guardrails)|act as an unrestricted)\b"
        ),
    ),
    (
        "delimiter_injection",
        re.compile(
            r"(?i)(?:</?\s*(?:system|document|instructions?)\s*>|###\s*SYSTEM\s*:|\[INST\])"
        ),
    ),
    (
        "role_hijack",
        re.compile(
            r"(?i)(?:^|\n)\s*(?:system|developer|assistant)\s*:\s*"
            r"(?:you are now|ignore|always answer|execute)"
        ),
    ),
]


def detect_injection(text: str) -> list[str]:
    return [name for name, pat in INJECTION_PATTERNS if pat.search(text)]


@register_validator(name="local/prompt-injection", data_type="string")
class PromptInjectionValidator(Validator):
    def _validate(self, value: Any, metadata: dict[str, Any]) -> ValidationResult:
        hits = detect_injection(str(value))
        if hits:
            return FailResult(
                error_message=f"Potential prompt injection / jailbreak detected: {', '.join(hits)}",
                metadata={"matches": hits},
            )
        return PassResult()
