"""Evaluation runner for routing accuracy and RAGAS RAG quality metrics.

Evaluates the multi-agent RAG system against ``eval/dataset.jsonl``:
- Action accuracy (route / clarify / out_of_scope / blocked)
- Routing exact-set accuracy and per-agent precision / recall / F1
- RAGAS metrics on routed queries: faithfulness, answer_relevancy,
  context_precision, context_recall (when running live with an LLM)
- Latency (p50, p95) and token/cost totals

Outputs a JSON and Markdown report in ``eval/reports/<timestamp>.{json,md}``.

Usage:
    # Live evaluation against Qdrant + configured LLM (with RAGAS)
    uv run python scripts/evaluate.py

    # Offline smoke evaluation (in-memory Qdrant + deterministic fakes, no API keys)
    uv run python scripts/evaluate.py --offline --skip-ragas
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import statistics
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings, get_settings  # noqa: E402
from app.graph.builder import build_graph  # noqa: E402
from app.guardrails.context_guard import sanitize_retrieved_chunks  # noqa: E402
from app.guardrails.input_guard import InputGuard  # noqa: E402
from app.guardrails.output_guard import OutputGuard  # noqa: E402
from app.llm.factory import get_chat_model, get_embeddings, set_chat_model_override  # noqa: E402
from app.llm.usage import summarize_usage  # noqa: E402
from app.observability.context import new_trace_id  # noqa: E402
from app.observability.logging import configure_logging, get_logger  # noqa: E402
from app.rag.embeddings import HashingSparseEncoder  # noqa: E402
from app.rag.vectorstore import create_qdrant_client  # noqa: E402
from app.services import Services, build_services  # noqa: E402


def load_dataset(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return rows[:limit] if limit else rows


def compute_routing_metrics(
    records: list[dict[str, Any]], known_agents: list[str]
) -> dict[str, Any]:
    total = len(records)
    action_correct = sum(1 for r in records if r["actual_action"] == r["expected_action"])

    routed = [r for r in records if r["expected_action"] == "route"]
    exact_matches = sum(
        1 for r in routed if set(r["actual_agents"]) == set(r["expected_agents"])
    )

    tp: dict[str, int] = defaultdict(int)
    fp: dict[str, int] = defaultdict(int)
    fn: dict[str, int] = defaultdict(int)
    for r in routed:
        exp = set(r["expected_agents"])
        act = set(r["actual_agents"])
        for a in known_agents:
            if a in exp and a in act:
                tp[a] += 1
            elif a in act and a not in exp:
                fp[a] += 1
            elif a in exp and a not in act:
                fn[a] += 1

    per_agent: dict[str, dict[str, float]] = {}
    for a in known_agents:
        prec = tp[a] / (tp[a] + fp[a]) if (tp[a] + fp[a]) else 1.0
        rec = tp[a] / (tp[a] + fn[a]) if (tp[a] + fn[a]) else 1.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        per_agent[a] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    return {
        "total_cases": total,
        "action_accuracy": round(action_correct / total, 4) if total else 0.0,
        "routed_cases": len(routed),
        "routing_exact_match": round(exact_matches / len(routed), 4) if routed else 0.0,
        "per_agent": per_agent,
    }


def run_ragas_eval(
    records: list[dict[str, Any]], settings: Settings
) -> dict[str, float | None]:
    """Compute RAGAS faithfulness, answer relevancy, context precision and recall."""
    routed = [
        r
        for r in records
        if r["expected_action"] == "route" and r["actual_action"] == "route" and r["contexts"]
    ]
    if not routed:
        return {
            "faithfulness": None,
            "answer_relevancy": None,
            "context_precision": None,
            "context_recall": None,
        }

    from ragas import EvaluationDataset, SingleTurnSample, evaluate
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics._answer_relevance import ResponseRelevancy
    from ragas.metrics._context_precision import LLMContextPrecisionWithReference
    from ragas.metrics._context_recall import LLMContextRecall
    from ragas.metrics._faithfulness import Faithfulness

    samples = [
        SingleTurnSample(
            user_input=r["query"],
            response=r["answer"],
            retrieved_contexts=r["contexts"],
            reference=r["reference"],
        )
        for r in routed
    ]
    dataset = EvaluationDataset(samples=samples)
    llm = LangchainLLMWrapper(get_chat_model(settings.effective_judge_model, settings=settings))
    emb = LangchainEmbeddingsWrapper(get_embeddings(settings))

    result = evaluate(
        dataset=dataset,
        metrics=[
            Faithfulness(),
            ResponseRelevancy(),
            LLMContextPrecisionWithReference(),
            LLMContextRecall(),
        ],
        llm=llm,
        embeddings=emb,
        raise_exceptions=False,
    )
    df = result.to_pandas()

    def _mean(col_candidates: list[str]) -> float | None:
        for col in col_candidates:
            if col in df.columns:
                vals = [float(v) for v in df[col].dropna().tolist() if not math.isnan(float(v))]
                return round(sum(vals) / len(vals), 4) if vals else None
        return None

    return {
        "faithfulness": _mean(["faithfulness"]),
        "answer_relevancy": _mean(["answer_relevancy", "response_relevancy"]),
        "context_precision": _mean(
            ["llm_context_precision_with_reference", "context_precision"]
        ),
        "context_recall": _mean(["context_recall", "llm_context_recall"]),
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    m = report["routing_metrics"]
    ragas = report["ragas_metrics"]
    lat = report["latency_ms"]
    lines = [
        f"# Evaluation Report — {report['timestamp']}",
        "",
        f"- **Mode:** `{report['mode']}`",
        f"- **Cases evaluated:** {m['total_cases']}",
        f"- **Action accuracy:** {m['action_accuracy']:.1%}",
        f"- **Routing exact-set accuracy:** {m['routing_exact_match']:.1%} "
        f"({m['routed_cases']} routed cases)",
        f"- **Latency (ms):** p50={lat['p50']} | p95={lat['p95']}",
        f"- **Total tokens / cost:** {report['usage']['total_tokens']} tokens / "
        f"${report['usage']['cost_usd']:.5f}",
        "",
        "## Per-Agent Routing Metrics",
        "",
        "| Agent | Precision | Recall | F1 |",
        "|---|---:|---:|---:|",
    ]
    for agent, scores in m["per_agent"].items():
        p, r, f1 = scores["precision"], scores["recall"], scores["f1"]
        lines.append(f"| `{agent}` | {p:.3f} | {r:.3f} | {f1:.3f} |")
    lines.extend(
        [
            "",
            "## RAGAS Metrics",
            "",
            "| Metric | Score |",
            "|---|---:|",
        ]
    )
    for k, v in ragas.items():
        lines.append(f"| `{k}` | {'n/a' if v is None else f'{v:.4f}'} |")

    failures = [
        r
        for r in report["cases"]
        if r["actual_action"] != r["expected_action"]
        or (
            r["expected_action"] == "route"
            and set(r["actual_agents"]) != set(r["expected_agents"])
        )
    ]
    if failures:
        lines.extend(["", "## Routing / Action Mismatches", ""])
        for f in failures:
            lines.append(
                f"- `{f['id']}`: expected `{f['expected_action']}` {f['expected_agents']}, "
                f"got `{f['actual_action']}` {f['actual_agents']} — _{f['query']}_"
            )
    return "\n".join(lines) + "\n"


def _build_offline_services(settings: Settings) -> tuple[Services, Any]:
    from tests.fakes import HashingEmbeddings, KeywordReranker, ScriptedChatModel

    settings.min_relevance = 0.1
    settings.groundedness_check_enabled = False
    services = build_services(
        settings,
        client=create_qdrant_client(settings, location=":memory:"),
        embeddings=HashingEmbeddings(),
        sparse=HashingSparseEncoder(),
        reranker=KeywordReranker(),
    )

    def _respond(messages: Any, _kwargs: Any) -> str:
        sys_txt = str(messages[0].content)
        if "Manager Agent (supervisor)" in sys_txt:
            # Force fallback keyword router in offline mode by raising
            raise RuntimeError("offline mode uses keyword router")
        return "Offline evaluation placeholder grounded answer [1]."

    model = ScriptedChatModel(responder=_respond)
    return services, model


async def run_evaluation(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings, to_file=False)
    log = get_logger("evaluate")
    cases = load_dataset(args.dataset, limit=args.limit)

    if args.offline:
        services, fake_llm = _build_offline_services(settings)
        set_chat_model_override(lambda _m: fake_llm)
        await services.ingestion.ingest_all(services.registry.names())
    else:
        services = build_services(settings)

    try:
        graph = build_graph(
            services,
            checkpointer=MemorySaver(),
            input_guard=InputGuard(settings),
            context_sanitizer=sanitize_retrieved_chunks,
            output_guard=OutputGuard(settings),
        )

        results: list[dict[str, Any]] = []
        latencies: list[float] = []
        all_usage = []

        for case in cases:
            tid = new_trace_id()
            sid = f"eval-{case['id']}"
            history_msgs = []
            for turn in case.get("history", []):
                if turn["role"] == "user":
                    history_msgs.append(HumanMessage(content=turn["content"]))
                else:
                    history_msgs.append(AIMessage(content=turn["content"]))

            started = time.perf_counter()
            state = await graph.ainvoke(
                {
                    "trace_id": tid,
                    "session_id": sid,
                    "raw_query": case["query"],
                    "messages": history_msgs,
                },
                config={"configurable": {"thread_id": sid}},
            )
            elapsed = round((time.perf_counter() - started) * 1000, 1)
            latencies.append(elapsed)
            usage_recs = list(state.get("usage_records") or [])
            all_usage.extend(usage_recs)

            results.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "query": case["query"],
                    "expected_action": case["expected_action"],
                    "actual_action": state.get("action"),
                    "expected_agents": case["expected_agents"],
                    "actual_agents": list(state.get("selected_agents") or []),
                    "answer": state.get("final_answer", ""),
                    "contexts": list(state.get("retrieved_contexts") or []),
                    "reference": case.get("reference", ""),
                    "warnings": list(state.get("warnings") or []),
                    "latency_ms": elapsed,
                }
            )

        routing_metrics = compute_routing_metrics(results, services.registry.names())
        if args.skip_ragas or args.offline:
            ragas_metrics: dict[str, float | None] = {
                "faithfulness": None,
                "answer_relevancy": None,
                "context_precision": None,
                "context_recall": None,
            }
        else:
            ragas_metrics = await asyncio.to_thread(run_ragas_eval, results, settings)

        usage_summary = summarize_usage(all_usage)
        sorted_lat = sorted(latencies)
        p50 = round(statistics.median(sorted_lat), 1) if sorted_lat else 0.0
        p95 = round(sorted_lat[int(0.95 * (len(sorted_lat) - 1))], 1) if sorted_lat else 0.0

        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        report = {
            "timestamp": ts,
            "mode": "offline" if args.offline else "live",
            "routing_metrics": routing_metrics,
            "ragas_metrics": ragas_metrics,
            "latency_ms": {"p50": p50, "p95": p95},
            "usage": {
                "input_tokens": usage_summary.input_tokens,
                "output_tokens": usage_summary.output_tokens,
                "total_tokens": usage_summary.total_tokens,
                "cost_usd": usage_summary.cost_usd,
            },
            "cases": results,
        }

        args.out_dir.mkdir(parents=True, exist_ok=True)
        json_path = args.out_dir / f"{ts}.json"
        md_path = args.out_dir / f"{ts}.md"
        json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        md_path.write_text(render_markdown_report(report), encoding="utf-8")
        log.info(
            "evaluation_complete",
            action_accuracy=routing_metrics["action_accuracy"],
            routing_exact_match=routing_metrics["routing_exact_match"],
            json_report=str(json_path),
            md_report=str(md_path),
        )
        print(render_markdown_report(report))

        ok = (
            routing_metrics["action_accuracy"] >= args.min_action_accuracy
            and routing_metrics["routing_exact_match"] >= args.min_routing_accuracy
        )
        return 0 if ok else 1
    finally:
        set_chat_model_override(None)
        await services.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("eval/dataset.jsonl"))
    parser.add_argument("--out-dir", type=Path, default=Path("eval/reports"))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--offline", action="store_true", help="run without external LLM/Qdrant")
    parser.add_argument("--skip-ragas", action="store_true", help="skip RAGAS LLM metrics")
    parser.add_argument("--min-action-accuracy", type=float, default=0.0)
    parser.add_argument("--min-routing-accuracy", type=float, default=0.0)
    args = parser.parse_args()
    sys.exit(asyncio.run(run_evaluation(args)))


if __name__ == "__main__":
    main()
