"""LangGraph node implementations and conditional routing functions."""

from __future__ import annotations

import time
from typing import Any, Protocol

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.types import Send

from app.agents.manager import ManagerAgent
from app.agents.specialist import ContextSanitizer, SpecialistAgent
from app.agents.synthesizer import AnswerSynthesizer
from app.config import Settings
from app.graph.state import GraphState, SpecialistTaskState
from app.llm.usage import UsageRecord
from app.observability.logging import get_logger
from app.rag.citations import Citation
from app.services import Services

log = get_logger(__name__)


class InputGuardProto(Protocol):
    async def check(self, text: str) -> Any: ...


class OutputGuardProto(Protocol):
    async def check(
        self,
        answer: str,
        citations: list[Citation],
        contexts: list[str],
        *,
        found_relevant: bool,
    ) -> Any: ...


def _trim_history(messages: list[BaseMessage], max_messages: int) -> list[BaseMessage]:
    return list(messages[-max_messages:]) if max_messages > 0 else []


class GraphNodes:
    def __init__(
        self,
        services: Services,
        *,
        input_guard: InputGuardProto | None = None,
        context_sanitizer: ContextSanitizer | None = None,
        output_guard: OutputGuardProto | None = None,
    ) -> None:
        self.services = services
        self.settings: Settings = services.settings
        self.manager = ManagerAgent(services.registry, self.settings)
        self.synthesizer = AnswerSynthesizer(self.settings)
        self.specialists: dict[str, SpecialistAgent] = {
            spec.name: SpecialistAgent(
                spec,
                services.retriever,
                self.settings,
                context_sanitizer=context_sanitizer,
            )
            for spec in services.registry
        }
        self.input_guard = input_guard
        self.output_guard = output_guard

    async def input_guard_node(self, state: GraphState) -> dict[str, Any]:
        started = time.perf_counter()
        raw_query = state["raw_query"].strip()
        updates: dict[str, Any] = {
            # Reset per-turn accumulated fields
            "specialist_outputs": None,
            "warnings": None,
            "guardrail_events": None,
            "usage_records": None,
            "timings_ms": None,
            "citations": [],
            "retrieved_contexts": [],
            "selected_agents": [],
            "handoff_count": 0,
            "blocked": False,
            "block_reason": None,
            "status": "input_checked",
        }

        if self.input_guard is None:
            updates["sanitized_query"] = raw_query
            updates["timings_ms"] = {
                "input_guard": round((time.perf_counter() - started) * 1000, 1)
            }
            return updates

        res = await self.input_guard.check(raw_query)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        updates["timings_ms"] = {"input_guard": elapsed}
        if res.events:
            updates["guardrail_events"] = res.events
        if res.warnings:
            updates["warnings"] = res.warnings
        if res.usage:
            updates["usage_records"] = res.usage

        if not res.allowed:
            updates.update(
                {
                    "blocked": True,
                    "block_reason": res.block_reason,
                    "action": "blocked",
                    "status": "blocked",
                    "sanitized_query": res.sanitized_text,
                    "final_answer": res.user_message,
                }
            )
            return updates

        updates["sanitized_query"] = res.sanitized_text
        return updates

    async def manager_node(self, state: GraphState) -> dict[str, Any]:
        started = time.perf_counter()
        query = state.get("sanitized_query") or state["raw_query"]
        history = _trim_history(state.get("messages", []), self.settings.max_history_messages)

        decision, usage = await self.manager.route(query, history=history)
        elapsed = round((time.perf_counter() - started) * 1000, 1)

        out: dict[str, Any] = {
            "action": decision.action,
            "selected_agents": decision.agents,
            "standalone_query": decision.standalone_query,
            "routing_reason": decision.reason,
            "handoff_count": len(decision.agents),
            "status": f"routed:{decision.action}",
            "usage_records": usage,
            "timings_ms": {"manager": elapsed},
        }
        if decision.action == "clarify":
            msg = decision.clarifying_question or "Could you clarify your question?"
            out["final_answer"] = msg
            out["messages"] = [HumanMessage(content=query), AIMessage(content=msg)]
        elif decision.action == "out_of_scope":
            msg = decision.decline_message or "That question is outside my scope."
            out["final_answer"] = msg
            out["messages"] = [HumanMessage(content=query), AIMessage(content=msg)]
        return out

    async def specialist_node(self, task: SpecialistTaskState) -> dict[str, Any]:
        agent_name = task["agent_name"]
        agent = self.specialists[agent_name]
        result, usage = await agent.run(task["standalone_query"], history=task.get("history"))
        out: dict[str, Any] = {
            "specialist_outputs": [result],
            "usage_records": usage,
            "timings_ms": {f"agent.{agent_name}": result.latency_ms},
        }
        if result.warnings:
            out["warnings"] = result.warnings
        return out

    async def synthesize_node(self, state: GraphState) -> dict[str, Any]:
        started = time.perf_counter()
        results = list(state.get("specialist_outputs") or [])
        order = {name: i for i, name in enumerate(state.get("selected_agents") or [])}
        results.sort(key=lambda r: order.get(r.agent, 99))

        query = state.get("standalone_query") or state["sanitized_query"]
        merged, citations, usage = await self.synthesizer.merge(query, results)
        contexts = [ctx for r in results for ctx in r.retrieved_contexts]
        elapsed = round((time.perf_counter() - started) * 1000, 1)

        return {
            "final_answer": merged,
            "citations": citations,
            "retrieved_contexts": contexts,
            "status": "synthesized",
            "usage_records": usage,
            "timings_ms": {"synthesize": elapsed},
        }

    async def output_guard_node(self, state: GraphState) -> dict[str, Any]:
        started = time.perf_counter()
        answer = state.get("final_answer", "")
        citations = list(state.get("citations") or [])
        contexts = list(state.get("retrieved_contexts") or [])
        results = list(state.get("specialist_outputs") or [])
        found_relevant = any(r.found_relevant for r in results)

        warnings: list[str] = []
        events: list[dict[str, Any]] = []
        usage: list[UsageRecord] = []

        if self.output_guard is not None:
            res = await self.output_guard.check(
                answer, citations, contexts, found_relevant=found_relevant
            )
            answer = res.sanitized_answer
            citations = res.citations
            warnings.extend(res.warnings)
            events.extend(res.events)
            usage.extend(res.usage)

        elapsed = round((time.perf_counter() - started) * 1000, 1)
        user_query = state.get("sanitized_query") or state["raw_query"]

        return {
            "final_answer": answer,
            "citations": citations,
            "status": "completed",
            "warnings": warnings,
            "guardrail_events": events,
            "usage_records": usage,
            "timings_ms": {"output_guard": elapsed},
            "messages": [HumanMessage(content=user_query), AIMessage(content=answer)],
        }


def route_after_input_guard(state: GraphState) -> str:
    return "end" if state.get("blocked") else "manager"


def route_after_manager(state: GraphState) -> list[Send] | str:
    if state.get("action") != "route":
        return "end"
    agents = state.get("selected_agents") or []
    if not agents:
        return "end"
    history = list(state.get("messages", []))[-6:]
    query = state.get("standalone_query") or state.get("sanitized_query") or state["raw_query"]
    return [
        Send(
            "specialist",
            SpecialistTaskState(agent_name=name, standalone_query=query, history=history),
        )
        for name in agents
    ]
