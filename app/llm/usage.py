"""Per-request token usage and cost accounting."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field

from app.llm.factory import model_name_only

# Fallback pricing (USD per 1M tokens) when MODEL_PRICING_JSON does not list the model.
DEFAULT_PRICING: dict[str, dict[str, float]] = {
    "gpt-4.1-mini": {"input": 0.40, "output": 1.60},
    "gpt-4.1": {"input": 2.00, "output": 8.00},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "claude-sonnet-4-5": {"input": 3.00, "output": 15.00},
    "gemini-3.5-flash-lite": {"input": 0.10, "output": 0.40},
    "gemini-2.5-flash": {"input": 0.15, "output": 0.60},
}


class UsageRecord(BaseModel):
    step: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0


class UsageSummary(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    by_step: list[UsageRecord] = Field(default_factory=list)


def estimate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    custom_pricing: dict[str, dict[str, float]] | None = None,
) -> float:
    table = {**DEFAULT_PRICING, **(custom_pricing or {})}
    short = model_name_only(model)
    price = table.get(model) or table.get(short)
    if not price:
        # Prefix match for versioned model names like gpt-4.1-mini-2025-04-14
        for key, val in table.items():
            if short.startswith(key):
                price = val
                break
    if not price:
        return 0.0
    cost = (input_tokens * price.get("input", 0.0) + output_tokens * price.get("output", 0.0)) / 1e6
    return round(cost, 6)


def record_from_message(
    step: str,
    message: Any,
    fallback_model: str,
    custom_pricing: dict[str, dict[str, float]] | None = None,
) -> UsageRecord:
    input_tokens = 0
    output_tokens = 0
    total_tokens = 0
    model = fallback_model

    if isinstance(message, AIMessage):
        meta = message.usage_metadata or {}
        input_tokens = int(meta.get("input_tokens", 0) or 0)
        output_tokens = int(meta.get("output_tokens", 0) or 0)
        total_tokens = int(meta.get("total_tokens", input_tokens + output_tokens) or 0)
        resp_meta = message.response_metadata or {}
        if resp_meta.get("model_name"):
            model = str(resp_meta["model_name"])

    cost = estimate_cost(model, input_tokens, output_tokens, custom_pricing)
    return UsageRecord(
        step=step,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_usd=cost,
    )


def summarize_usage(records: list[UsageRecord]) -> UsageSummary:
    return UsageSummary(
        input_tokens=sum(r.input_tokens for r in records),
        output_tokens=sum(r.output_tokens for r in records),
        total_tokens=sum(r.total_tokens for r in records),
        cost_usd=round(sum(r.cost_usd for r in records), 6),
        by_step=list(records),
    )
