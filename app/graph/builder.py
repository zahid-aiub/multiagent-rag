"""LangGraph workflow assembly."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.agents.specialist import ContextSanitizer
from app.graph.nodes import (
    GraphNodes,
    InputGuardProto,
    OutputGuardProto,
    route_after_input_guard,
    route_after_manager,
)
from app.graph.state import GraphState
from app.services import Services


def build_graph(
    services: Services,
    *,
    checkpointer: BaseCheckpointSaver | None = None,
    input_guard: InputGuardProto | None = None,
    context_sanitizer: ContextSanitizer | None = None,
    output_guard: OutputGuardProto | None = None,
) -> Any:
    nodes = GraphNodes(
        services,
        input_guard=input_guard,
        context_sanitizer=context_sanitizer,
        output_guard=output_guard,
    )
    graph = StateGraph(GraphState)
    graph.add_node("input_guard", nodes.input_guard_node)
    graph.add_node("manager", nodes.manager_node)
    graph.add_node("specialist", nodes.specialist_node)
    graph.add_node("synthesize", nodes.synthesize_node)
    graph.add_node("output_guard", nodes.output_guard_node)

    graph.add_edge(START, "input_guard")
    graph.add_conditional_edges(
        "input_guard",
        route_after_input_guard,
        {"manager": "manager", "end": END},
    )
    graph.add_conditional_edges(
        "manager",
        route_after_manager,
        {"end": END, "specialist": "specialist"},
    )
    graph.add_edge("specialist", "synthesize")
    graph.add_edge("synthesize", "output_guard")
    graph.add_edge("output_guard", END)

    return graph.compile(checkpointer=checkpointer)
