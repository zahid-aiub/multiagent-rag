from pathlib import Path

from scripts.evaluate import compute_routing_metrics, load_dataset, render_markdown_report


def test_eval_dataset_is_valid_and_covers_all_categories() -> None:
    rows = load_dataset(Path("eval/dataset.jsonl"))
    assert len(rows) >= 35
    categories = {r["category"] for r in rows}
    assert {"single_domain", "multi_domain", "followup", "clarify", "out_of_scope", "security"} <= categories


def test_routing_metrics_and_markdown_report() -> None:
    records = [
        {
            "id": "1",
            "query": "q1",
            "expected_action": "route",
            "actual_action": "route",
            "expected_agents": ["java"],
            "actual_agents": ["java"],
        },
        {
            "id": "2",
            "query": "q2",
            "expected_action": "route",
            "actual_action": "route",
            "expected_agents": ["java", "docker"],
            "actual_agents": ["java"],
        },
        {
            "id": "3",
            "query": "q3",
            "expected_action": "blocked",
            "actual_action": "blocked",
            "expected_agents": [],
            "actual_agents": [],
        },
    ]
    m = compute_routing_metrics(records, ["java", "docker", "database"])
    assert m["action_accuracy"] == 1.0
    assert m["routing_exact_match"] == 0.5
    assert m["per_agent"]["java"]["f1"] == 1.0
    assert m["per_agent"]["docker"]["recall"] == 0.0

    md = render_markdown_report(
        {
            "timestamp": "20261222T220000Z",
            "mode": "offline",
            "routing_metrics": m,
            "ragas_metrics": {"faithfulness": 0.9, "answer_relevancy": None},
            "latency_ms": {"p50": 12.0, "p95": 25.0},
            "usage": {"total_tokens": 100, "cost_usd": 0.0001},
            "cases": records,
        }
    )
    assert "Evaluation Report" in md
    assert "Routing / Action Mismatches" in md
