"""Registry of specialist agents."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from app.agents.base import AgentSpec


class AgentRegistry:
    def __init__(self, specs: Iterable[AgentSpec] = ()) -> None:
        self._specs: dict[str, AgentSpec] = {}
        for spec in specs:
            self.register(spec)

    def register(self, spec: AgentSpec) -> None:
        if spec.name in self._specs:
            raise ValueError(f"Agent '{spec.name}' is already registered")
        self._specs[spec.name] = spec

    def get(self, name: str) -> AgentSpec:
        try:
            return self._specs[name]
        except KeyError as exc:
            raise KeyError(f"Unknown agent '{name}'. Known: {self.names()}") from exc

    def names(self) -> list[str]:
        return list(self._specs)

    def __contains__(self, name: object) -> bool:
        return name in self._specs

    def __iter__(self) -> Iterator[AgentSpec]:
        return iter(self._specs.values())

    def __len__(self) -> int:
        return len(self._specs)


def default_registry() -> AgentRegistry:
    """Registry with the built-in specialists (see ``app/agents/specialists``)."""
    from app.agents.specialists import BUILTIN_SPECS

    return AgentRegistry(BUILTIN_SPECS)
