"""Agent specifications.

A specialist agent is fully described by an :class:`AgentSpec`. All
specialists share the same runtime implementation
(:class:`app.agents.specialist.SpecialistAgent`), so adding a new domain only
requires a new spec module + knowledge-base folder.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AgentSpec:
    name: str  # also the domain key: collection = f"{prefix}{name}", data dir = data/<name>
    display_name: str
    description: str  # shown to the Manager's router: what this agent covers
    expertise: str  # injected into the specialist system prompt
    keywords: tuple[str, ...] = field(default_factory=tuple)  # fallback keyword router
    examples: tuple[str, ...] = field(default_factory=tuple)  # few-shot routing examples

    def __post_init__(self) -> None:
        if not self.name.isidentifier() or not self.name.islower():
            raise ValueError(f"Agent name must be a lowercase identifier: {self.name!r}")
