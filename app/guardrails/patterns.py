"""Shared detection patterns for PII and secrets.

Used by the guardrail validators *and* by the log redaction processor so that
raw PII or secrets never reach logs, traces or responses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    kind: str
    start: int
    end: int
    value: str


def _luhn_ok(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    checksum = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


# Order matters: more specific patterns first.
PII_PATTERNS: dict[str, re.Pattern[str]] = {
    "EMAIL": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "CREDIT_CARD": re.compile(r"\b(?:\d[ -]?){12,18}\d\b"),
    "IBAN": re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b"),
    "US_SSN": re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"),
    "PHONE": re.compile(
        r"(?<![\w.])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?)?"
        r"\d{2,4}[ .-]\d{3,4}[ .-]\d{3,4}(?![\w.])"
    ),
    # IPv4 public-looking addresses. Private/doc ranges are common in tech answers
    # (127.0.0.1, 10.x, 172.16-31.x, 192.168.x, 0.0.0.0) and are not treated as PII.
    "IP_ADDRESS": re.compile(
        r"\b(?!(?:10|127|0)\.)(?!192\.168\.)(?!172\.(?:1[6-9]|2\d|3[01])\.)"
        r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}\b"
    ),
}

SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "PRIVATE_KEY": re.compile(
        r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----[\s\S]*?"
        r"(?:-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----|$)"
    ),
    "AWS_ACCESS_KEY": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "OPENAI_KEY": re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}\b"),
    "ANTHROPIC_KEY": re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
    "LANGFUSE_KEY": re.compile(r"\b(?:pk|sk)-lf-[A-Za-z0-9-]{10,}\b"),
    "GITHUB_TOKEN": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    "GOOGLE_API_KEY": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "SLACK_TOKEN": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "JWT": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    # password inside a connection string: scheme://user:password@host
    "CONNECTION_STRING_PASSWORD": re.compile(
        r"(?P<prefix>\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s:/@]+:)(?P<secret>[^\s@/]{3,})(?=@)"
    ),
    # key=value style assignments with realistic-looking secret values
    "SECRET_ASSIGNMENT": re.compile(
        r"(?i)(?P<prefix>\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|"
        r"client[_-]?secret|password|passwd|pwd)\b\s*[:=]\s*[\"']?)"
        r"(?P<secret>(?=[^\s\"']*\d)(?=[^\s\"']*[A-Za-z])[^\s\"'<>${}]{8,})"
    ),
}

# Placeholder-looking values that should never be flagged as real secrets.
_PLACEHOLDER_RE = re.compile(
    r"(?i)^(?:\$\{?[A-Z_]+\}?|<[^>]+>|x{3,}|\*{3,}|changeme|example|secret|password|"
    r"your[_-]?\w+|my[_-]?\w+|test\w*|dummy\w*|placeholder)$"
)


def find_pii(text: str) -> list[Finding]:
    findings: list[Finding] = []
    taken: list[tuple[int, int]] = []
    for kind, pattern in PII_PATTERNS.items():
        for m in pattern.finditer(text):
            if any(s < m.end() and m.start() < e for s, e in taken):
                continue
            value = m.group(0)
            if kind == "CREDIT_CARD" and not _luhn_ok(value):
                continue
            if kind == "PHONE" and sum(c.isdigit() for c in value) < 9:
                continue
            findings.append(Finding(kind, m.start(), m.end(), value))
            taken.append((m.start(), m.end()))
    return sorted(findings, key=lambda f: f.start)


def find_secrets(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for kind, pattern in SECRET_PATTERNS.items():
        for m in pattern.finditer(text):
            if "secret" in pattern.groupindex:
                start, end = m.span("secret")
                value = m.group("secret")
                if _PLACEHOLDER_RE.match(value):
                    continue
            else:
                start, end = m.span()
                value = m.group(0)
            if any(f.start < end and start < f.end for f in findings):
                continue
            findings.append(Finding(kind, start, end, value))
    return sorted(findings, key=lambda f: f.start)


def _apply(text: str, findings: list[Finding]) -> str:
    out: list[str] = []
    cursor = 0
    for f in sorted(findings, key=lambda f: f.start):
        if f.start < cursor:
            continue
        out.append(text[cursor : f.start])
        out.append(f"[REDACTED_{f.kind}]")
        cursor = f.end
    out.append(text[cursor:])
    return "".join(out)


def mask_pii(text: str) -> tuple[str, list[Finding]]:
    findings = find_pii(text)
    return _apply(text, findings), findings


def mask_secrets(text: str) -> tuple[str, list[Finding]]:
    findings = find_secrets(text)
    return _apply(text, findings), findings


def redact_text(text: str) -> str:
    """Remove secrets and PII from arbitrary text (used for logs)."""
    text, _ = mask_secrets(text)
    text, _ = mask_pii(text)
    return text
