"""Hybrid retrieval: dense + BM25 sparse (RRF fusion in Qdrant) -> rerank -> threshold."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.observability.logging import get_logger
from app.observability.tracing import trace_span
from app.rag.embeddings import DenseEncoder, SparseEncoder
from app.rag.reranker import Reranker
from app.rag.vectorstore import DENSE, QdrantStore

log = get_logger(__name__)


@dataclass
class RetrievedChunk:
    id: str
    text: str
    metadata: dict[str, Any]
    score: float  # final relevance in [0, 1]
    dense_score: float
    rerank_score: float | None = None

    @property
    def source(self) -> str:
        return str(self.metadata.get("source", "unknown"))


@dataclass
class RetrievalResult:
    query: str
    domain: str
    chunks: list[RetrievedChunk] = field(default_factory=list)
    candidates: int = 0
    latency_ms: float = 0.0
    error: str | None = None

    @property
    def has_relevant(self) -> bool:
        return bool(self.chunks)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class HybridRetriever:
    def __init__(self, store: QdrantStore, dense: DenseEncoder, sparse: SparseEncoder,
                 reranker: Reranker | None, settings: Settings) -> None:
        self.store = store
        self.dense = dense
        self.sparse = sparse
        self.reranker = reranker
        self.settings = settings

    async def retrieve(self, query: str, domain: str, top_k: int | None = None) -> RetrievalResult:
        s = self.settings
        top_k = top_k or s.retrieval_top_k
        collection = s.collection_for(domain)
        result = RetrievalResult(query=query, domain=domain)
        started = time.perf_counter()
        with trace_span(f"retrieval.{domain}", as_type="retriever",
                        input={"query": query, "collection": collection}) as span:
            if not await self.store.collection_exists(collection):
                result.error = f"collection '{collection}' does not exist (run ingestion)"
                log.warning("retrieval_missing_collection", collection=collection)
                span.update(output={"hits": 0}, level="WARNING", status_message=result.error)
                return result

            dense_vec = await self.dense.embed_query(query)
            sparse_vec = await self.sparse.embed_query(query)
            limit = s.retrieval_prefetch_k if self.reranker else max(top_k * 2, top_k)
            points = await self.store.hybrid_query(
                collection, dense_vec, sparse_vec, prefetch_k=s.retrieval_prefetch_k, limit=limit
            )
            result.candidates = len(points)

            chunks: list[RetrievedChunk] = []
            for p in points:
                payload = dict(p.payload or {})
                text = str(payload.pop("text", ""))
                vec = p.vector.get(DENSE) if isinstance(p.vector, dict) else None
                dense_score = max(0.0, _cosine(dense_vec, vec)) if vec else 0.0
                chunks.append(RetrievedChunk(id=str(p.id), text=text, metadata=payload,
                                             score=dense_score, dense_score=dense_score))

            if self.reranker and chunks:
                rerank_scores = await self.reranker.score(query, [c.text for c in chunks])
                for c, rs in zip(chunks, rerank_scores, strict=True):
                    c.rerank_score = rs
                    c.score = rs
            chunks.sort(key=lambda c: c.score, reverse=True)
            result.chunks = [c for c in chunks if c.score >= s.min_relevance][:top_k]
            result.latency_ms = round((time.perf_counter() - started) * 1000, 1)
            span.update(output={
                "candidates": result.candidates,
                "hits": len(result.chunks),
                "latency_ms": result.latency_ms,
                "results": [{"source": c.source, "section": c.metadata.get("section"),
                             "score": round(c.score, 4)} for c in result.chunks],
            })
        log.info("retrieval_done", domain=domain, candidates=result.candidates,
                 hits=len(result.chunks), latency_ms=result.latency_ms,
                 top_score=round(result.chunks[0].score, 4) if result.chunks else None)
        return result
