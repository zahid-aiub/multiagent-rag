"""LangGraph state definition and custom reducers."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

from app.agents.specialist import SpecialistResult
from app.llm.usage import UsageRecord
from app.rag.citations import Citation


def _resettable_list(current: list[Any], update: list[Any] | None) -> list[Any]:
    """Allow parallel nodes to append items while letting a new turn reset with ``None``."""
    if update is None:
        return []
    return [*current, *update]


def _merge_dict(current: dict[str, Any], update: dict[str, Any] | None) -> dict[str, Any]:
    if update is None:
        return {}
    return {**current, **update}


class GraphState(TypedDict, total=False):
    # Persistent conversation memory (across turns for a session_id)
    messages: Annotated[list[BaseMessage], add_messages]

    # Request identity
    trace_id: str
    session_id: str
    raw_query: str

    # Lifecycle & guardrails
    status: str
    sanitized_query: str
    blocked: bool
    block_reason: str | None

    # Manager routing
    action: str  # route | clarify | out_of_scope | blocked
    selected_agents: list[str]
    standalone_query: str
    routing_reason: str
    handoff_count: int

    # Parallel specialist fan-out results (reset to [] each turn via None)
    specialist_outputs: Annotated[list[SpecialistResult], _resettable_list]

    # Final output
    final_answer: str
    citations: list[Citation]
    retrieved_contexts: list[str]
    warnings: Annotated[list[str], _resettable_list]
    guardrail_events: Annotated[list[dict[str, Any]], _resettable_list]
    usage_records: Annotated[list[UsageRecord], _resettable_list]
    timings_ms: Annotated[dict[str, float], _merge_dict]


class SpecialistTaskState(TypedDict):
    """Input payload for a single parallel ``Send("specialist", ...)`` branch."""

    agent_name: str
    standalone_query: str
    history: list[BaseMessage]
