"""Composition root: builds the long-lived services shared by API, CLI and tests."""

from __future__ import annotations

from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from qdrant_client import AsyncQdrantClient

from app.agents.registry import AgentRegistry, default_registry
from app.config import Settings
from app.llm.factory import get_embeddings
from app.observability.logging import get_logger
from app.rag.embeddings import DenseEncoder, FastEmbedSparseEncoder, SparseEncoder
from app.rag.ingestion import IngestionPipeline
from app.rag.reranker import FastEmbedReranker, Reranker
from app.rag.retriever import HybridRetriever
from app.rag.vectorstore import QdrantStore, create_qdrant_client

log = get_logger(__name__)

_UNSET = object()


@dataclass
class Services:
    settings: Settings
    registry: AgentRegistry
    store: QdrantStore
    dense: DenseEncoder
    sparse: SparseEncoder
    reranker: Reranker | None
    retriever: HybridRetriever
    ingestion: IngestionPipeline

    async def aclose(self) -> None:
        await self.store.close()


def build_services(
    settings: Settings,
    *,
    client: AsyncQdrantClient | None = None,
    embeddings: Embeddings | None = None,
    sparse: SparseEncoder | None = None,
    reranker: Reranker | None | object = _UNSET,
    registry: AgentRegistry | None = None,
    load_reranker: bool = True,
) -> Services:
    cache_dir = str(settings.fastembed_cache_dir) if settings.fastembed_cache_dir else None
    store = QdrantStore(client or create_qdrant_client(settings))
    dense = DenseEncoder(embeddings or get_embeddings(settings))
    sparse_enc = sparse or FastEmbedSparseEncoder(settings.sparse_model, cache_dir=cache_dir)
    if reranker is _UNSET:
        reranker = (
            FastEmbedReranker(settings.reranker_model, cache_dir=cache_dir)
            if settings.reranker_enabled and load_reranker else None
        )
    retriever = HybridRetriever(store, dense, sparse_enc, reranker, settings)  # type: ignore[arg-type]
    ingestion = IngestionPipeline(store, dense, sparse_enc, settings)
    return Services(settings=settings, registry=registry or default_registry(), store=store,
                    dense=dense, sparse=sparse_enc, reranker=reranker,  # type: ignore[arg-type]
                    retriever=retriever, ingestion=ingestion)
