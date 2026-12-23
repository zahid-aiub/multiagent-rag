import pytest
from langchain_core.messages import AIMessage

from app.agents.base import AgentSpec
from app.agents.registry import AgentRegistry, default_registry
from app.llm.factory import extract_text
from app.llm.usage import estimate_cost, record_from_message, summarize_usage


def test_default_registry_contains_three_specialists() -> None:
    reg = default_registry()
    assert reg.names() == ["java", "docker", "database"]
    assert "java" in reg
    assert reg.get("docker").display_name == "Docker Agent"


def test_registry_can_add_new_agent_dynamically() -> None:
    reg = default_registry()
    reg.register(
        AgentSpec(
            name="kubernetes",
            display_name="Kubernetes Agent",
            description="Pods, deployments, services, Helm",
            expertise="You are a Kubernetes expert.",
            keywords=("k8s", "kubernetes", "pod"),
        )
    )
    assert "kubernetes" in reg
    assert len(reg) == 4


def test_registry_rejects_duplicates_and_invalid_names() -> None:
    reg = AgentRegistry()
    spec = AgentSpec(name="java", display_name="Java", description="d", expertise="e")
    reg.register(spec)
    with pytest.raises(ValueError):
        reg.register(spec)
    with pytest.raises(ValueError):
        AgentSpec(name="Bad-Name", display_name="Bad", description="d", expertise="e")


def test_usage_cost_accounting() -> None:
    pricing = {"my-model": {"input": 2.0, "output": 8.0}}
    assert estimate_cost("openai:my-model", 500_000, 250_000, pricing) == 3.0
    msg = AIMessage(
        content="hi",
        usage_metadata={"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500},
        response_metadata={"model_name": "my-model"},
    )
    rec = record_from_message("agent.java", msg, "fallback", pricing)
    assert rec.total_tokens == 1500
    assert rec.cost_usd == pytest.approx(0.006)
    summary = summarize_usage([rec, rec])
    assert summary.total_tokens == 3000
    assert summary.cost_usd == pytest.approx(0.012)


def test_extract_text_handles_string_and_gemini_blocks() -> None:
    assert extract_text(AIMessage(content="Hello world")) == "Hello world"
    gemini_msg = AIMessage(
        content=[
            {"type": "thinking", "thinking": "internal"},
            {"type": "text", "text": "### Answer\nUse virtual threads [1].", "extras": {"sig": "x"}},
        ]
    )
    assert extract_text(gemini_msg) == "### Answer\nUse virtual threads [1]."
