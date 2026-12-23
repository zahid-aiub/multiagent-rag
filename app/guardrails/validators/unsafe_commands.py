"""Unsafe / destructive command detector (Guardrails AI)."""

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

UNSAFE_COMMAND_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "drop_table_or_db",
        re.compile(r"(?i)\bDROP\s+(?:TABLE|DATABASE|SCHEMA)\b"),
        "Contains a destructive SQL DROP statement—verify target and back up data first.",
    ),
    (
        "truncate_table",
        re.compile(r"(?i)\bTRUNCATE\s+(?:TABLE\s+)?[A-Za-z_][\w.]*"),
        "Contains TRUNCATE TABLE, which empties all rows and acquires an exclusive lock.",
    ),
    (
        "delete_without_where",
        re.compile(r"(?i)\bDELETE\s+FROM\s+[A-Za-z_][\w.]*\s*(?:;|$|\n)"),
        "Contains a DELETE FROM statement without a WHERE clause—this will delete every row.",
    ),
    (
        "docker_system_prune_all",
        re.compile(r"(?i)\bdocker\s+system\s+prune\b[^\n]*?(?:-a\b|--all\b|--volumes\b)"),
        "Contains `docker system prune -a/--volumes`, which deletes unused images and volumes.",
    ),
    (
        "docker_volume_prune",
        re.compile(r"(?i)\bdocker\s+volume\s+(?:prune|rm)\b"),
        "Contains a Docker volume removal command that can permanently delete database data.",
    ),
    (
        "docker_compose_down_v",
        re.compile(r"(?i)\bdocker(?:\s+compose|-compose)\s+down\b[^\n]*?(?:-v\b|--volumes\b)"),
        "Contains `docker compose down -v`, which permanently deletes all named volumes.",
    ),
    (
        "docker_privileged",
        re.compile(r"(?i)(?:--privileged\b|privileged\s*:\s*true)"),
        "Runs a container in `--privileged` mode, granting near-root access to the host.",
    ),
    (
        "rm_rf_root",
        re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+/(?:\s|$|\*)"),
        "Contains a recursive force-delete against `/`.",
    ),
]


def detect_unsafe_commands(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for name, pat, warning in UNSAFE_COMMAND_RULES:
        if pat.search(text):
            found.append((name, warning))
    return found


@register_validator(name="local/unsafe-commands", data_type="string")
class UnsafeCommandValidator(Validator):
    def _validate(self, value: Any, metadata: dict[str, Any]) -> ValidationResult:
        hits = detect_unsafe_commands(str(value))
        if hits:
            warnings = [w for _, w in hits]
            return FailResult(
                error_message="; ".join(warnings),
                metadata={"rules": [n for n, _ in hits], "warnings": warnings},
            )
        return PassResult()
