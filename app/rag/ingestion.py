"""Ingestion pipeline: load -> chunk -> embed (dense + sparse) -> Qdrant upsert.

Ingestion is idempotent: chunk ids are deterministic and stale chunks of a
re-ingested source are removed.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from app.config import Settings
from app.observability.logging import get_logger
from app.rag.chunking import Chunk, DocumentChunker
from app.rag.embeddings import DenseEncoder, SparseEncoder
from app.rag.loaders import iter_supported_files, load_file
from app.rag.vectorstore import QdrantStore

log = get_logger(__name__)


@dataclass
class IngestStats:
    domain: str
    collection: str
    files: int = 0
    chunks: int = 0
    failed_files: list[str] = field(default_factory=list)
    duration_s: float = 0.0


class IngestionPipeline:
    def __init__(self, store: QdrantStore, dense: DenseEncoder, sparse: SparseEncoder,
                 settings: Settings) -> None:
        self.store = store
        self.dense = dense
        self.sparse = sparse
        self.settings = settings
        self.chunker = DocumentChunker(settings.chunk_size, settings.chunk_overlap)

    def load_and_chunk(self, directory: Path, domain: str) -> tuple[list[Chunk], list[str], int]:
        files = iter_supported_files(directory)
        chunks: list[Chunk] = []
        failed: list[str] = []
        for path in files:
            try:
                docs = load_file(path, base_dir=self.settings.data_dir)
                chunks.extend(self.chunker.split(docs, domain))
            except Exception as exc:
                failed.append(path.name)
                log.error("ingest_file_failed", file=path.name, error=str(exc))
        return chunks, failed, len(files)

    async def ingest_domain(self, domain: str, directory: Path | None = None, *,
                            recreate: bool = False) -> IngestStats:
        started = time.perf_counter()
        directory = directory or self.settings.data_dir / domain
        collection = self.settings.collection_for(domain)
        stats = IngestStats(domain=domain, collection=collection)

        chunks, failed, n_files = self.load_and_chunk(directory, domain)
        stats.files, stats.failed_files = n_files, failed
        await self.store.ensure_collection(collection, await self.dense.dimension(),
                                           recreate=recreate)
        if chunks:
            texts = [c.embedding_text for c in chunks]
            dense = await self.dense.embed_documents(texts)
            sparse = await self.sparse.embed_documents(texts)
            stats.chunks = await self.store.upsert_chunks(collection, chunks, dense, sparse)
            by_source: dict[str, list[str]] = defaultdict(list)
            for c in chunks:
                by_source[c.metadata["source"]].append(c.id)
            for source, ids in by_source.items():
                await self.store.delete_stale(collection, source, ids)

        stats.duration_s = round(time.perf_counter() - started, 2)
        log.info("ingest_domain_done", domain=domain, collection=collection, files=stats.files,
                 chunks=stats.chunks, failed=len(failed), duration_s=stats.duration_s)
        return stats

    async def ingest_all(self, domains: list[str], *, recreate: bool = False) -> list[IngestStats]:
        return [await self.ingest_domain(d, recreate=recreate) for d in domains]
