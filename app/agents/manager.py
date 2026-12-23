"""Manager Agent (Supervisor): intent classification, follow-up condensing, routing."""

from __future__ import annotations

import re
from typing import Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agents.prompts import manager_system_prompt
from app.agents.registry import AgentRegistry
from app.config import Settings
from app.llm.factory import get_chat_model
from app.llm.usage import UsageRecord, record_from_message
from app.observability.logging import get_logger
from app.observability.tracing import get_langchain_callbacks, trace_span

log = get_logger(__name__)

_AMBIGUOUS_RE = re.compile(
    r"^(?:help|hi|hello|hey|fix it|it doesn'?t work|error|why\??|slow|optimize it|"
    r"how does it work\??|what should i do\??)$",
    re.IGNORECASE,
)


class RoutingDecision(BaseModel):
    action: Literal["route", "clarify", "out_of_scope"]
    agents: list[str] = Field(default_factory=list)
    standalone_query: str = ""
    clarifying_question: str | None = None
    decline_message: str | None = None
    reason: str = ""


class ManagerAgent:
    def __init__(self, registry: AgentRegistry, settings: Settings) -> None:
        self.registry = registry
        self.settings = settings

    def _default_decline(self) -> str:
        topics = ", ".join(s.display_name.removesuffix(" Agent") for s in self.registry)
        return (
            f"I'm a technical assistant focused on {topics}. "
            "That question is outside my scope, so I can't answer it here."
        )

    def _keyword_fallback(self, query: str) -> RoutingDecision:
        q = query.strip()
        if len(q.split()) <= 2 and _AMBIGUOUS_RE.match(q):
            return RoutingDecision(
                action="clarify",
                standalone_query=q,
                clarifying_question=(
                    "Could you share a bit more detail—which technology (Java, Docker, or "
                    "databases) and what specific error or goal are you working on?"
                ),
                reason="fallback: ambiguous short query",
            )
        lowered = q.lower()
        matched = [
            spec.name
            for spec in self.registry
            if any(kw in lowered for kw in spec.keywords)
        ]
        if matched:
            return RoutingDecision(
                action="route",
                agents=matched[: self.settings.max_handoffs],
                standalone_query=q,
                reason="fallback: keyword match",
            )
        return RoutingDecision(
            action="out_of_scope",
            standalone_query=q,
            decline_message=self._default_decline(),
            reason="fallback: no domain keywords matched",
        )

    def _normalize(self, decision: RoutingDecision, query: str) -> RoutingDecision:
        decision.standalone_query = (decision.standalone_query or query).strip()
        valid = [a for a in dict.fromkeys(decision.agents) if a in self.registry]
        decision.agents = valid[: self.settings.max_handoffs]
        if decision.action == "route" and not decision.agents:
            decision.action = "out_of_scope"
            decision.decline_message = decision.decline_message or self._default_decline()
        if decision.action == "clarify" and not decision.clarifying_question:
            decision.clarifying_question = (
                "Could you clarify what you're trying to achieve and which technology "
                "(Java, Docker, or databases) this relates to?"
            )
        if decision.action == "out_of_scope" and not decision.decline_message:
            decision.decline_message = self._default_decline()
        return decision

    async def route(
        self, query: str, history: list[BaseMessage] | None = None
    ) -> tuple[RoutingDecision, list[UsageRecord]]:
        usage: list[UsageRecord] = []
        model_id = self.settings.effective_router_model
        with trace_span("manager.route", as_type="chain", input={"query": query}) as span:
            try:
                llm = get_chat_model(model_id, temperature=0.0, settings=self.settings)
                structured = llm.with_structured_output(RoutingDecision, include_raw=True)
                messages: list[BaseMessage] = [
                    SystemMessage(content=manager_system_prompt(self.registry)),
                    *(history or [])[-6:],
                    HumanMessage(content=query),
                ]
                raw_resp = await structured.ainvoke(
                    messages, config={"callbacks": get_langchain_callbacks()}
                )
                parsed = raw_resp.get("parsed") if isinstance(raw_resp, dict) else raw_resp
                raw_msg = raw_resp.get("raw") if isinstance(raw_resp, dict) else None
                if isinstance(raw_msg, AIMessage):
                    usage.append(
                        record_from_message(
                            "manager.route", raw_msg, model_id, self.settings.model_pricing
                        )
                    )
                if not isinstance(parsed, RoutingDecision):
                    raise ValueError("Structured routing output was empty or invalid")
                decision = self._normalize(parsed, query)
            except Exception as exc:
                log.warning("manager_route_fallback", error=str(exc))
                decision = self._keyword_fallback(query)

            span.update(output=decision.model_dump())
            log.info(
                "routing_decision",
                action=decision.action,
                agents=decision.agents,
                reason=decision.reason,
            )
            return decision, usage
