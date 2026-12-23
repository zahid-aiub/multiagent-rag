"""Qdrant access layer: collections, idempotent upserts and hybrid queries."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from qdrant_client import AsyncQdrantClient, models
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from app.config import Settings
from app.observability.logging import get_logger
from app.rag.chunking import Chunk
from app.rag.embeddings import SparseVec

log = get_logger(__name__)

DENSE = "dense"
SPARSE = "sparse"

_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential_jitter(initial=0.3, max=5),
    retry=retry_if_exception_type((ConnectionError, TimeoutError, OSError)),
    reraise=True,
)


def create_qdrant_client(settings: Settings, *, location: str | None = None) -> AsyncQdrantClient:
    """Create an async client. ``location=':memory:'`` gives an in-process instance (tests)."""
    if location:
        return AsyncQdrantClient(location=location)
    api_key = settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None
    return AsyncQdrantClient(url=settings.qdrant_url, api_key=api_key,
                             timeout=settings.qdrant_timeout_s)


class QdrantStore:
    def __init__(self, client: AsyncQdrantClient) -> None:
        self.client = client

    @_retry
    async def collection_exists(self, name: str) -> bool:
        return await self.client.collection_exists(name)

    async def ensure_collection(self, name: str, dim: int, *, recreate: bool = False) -> None:
        exists = await self.collection_exists(name)
        if exists and recreate:
            await self.client.delete_collection(name)
            exists = False
        if exists:
            info = await self.client.get_collection(name)
            vectors = info.config.params.vectors
            current = vectors.get(DENSE) if isinstance(vectors, dict) else None
            if current is not None and current.size != dim:
                raise ValueError(
                    f"Collection {name} has dense dim {current.size} but the embedding model "
                    f"produces {dim}. Re-run ingestion with --recreate."
                )
            return
        await self.client.create_collection(
            collection_name=name,
            vectors_config={DENSE: models.VectorParams(size=dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        for field in ("source", "domain", "doc_type"):
            try:
                await self.client.create_payload_index(
                    name, field_name=field, field_schema=models.PayloadSchemaType.KEYWORD
                )
            except Exception as exc:  # local mode does not support payload indexes
                log.debug("payload_index_skipped", collection=name, field=field, error=str(exc))
        log.info("collection_created", collection=name, dim=dim)

    @_retry
    async def _upsert_batch(self, name: str, points: list[models.PointStruct]) -> None:
        await self.client.upsert(collection_name=name, points=points, wait=True)

    async def upsert_chunks(
        self, name: str, chunks: Sequence[Chunk], dense: Sequence[list[float]],
        sparse: Sequence[SparseVec], batch_size: int = 64,
    ) -> int:
        if not (len(chunks) == len(dense) == len(sparse)):
            raise ValueError("chunks, dense and sparse vectors must have the same length")
        points = [
            models.PointStruct(
                id=c.id,
                vector={DENSE: d, SPARSE: models.SparseVector(indices=s.indices, values=s.values)},
                payload={"text": c.text, **c.metadata},
            )
            for c, d, s in zip(chunks, dense, sparse, strict=True)
        ]
        for i in range(0, len(points), batch_size):
            await self._upsert_batch(name, points[i : i + batch_size])
        return len(points)

    async def delete_stale(self, name: str, source: str, keep_ids: Sequence[str]) -> None:
        """Delete points of ``source`` that are not part of the latest ingestion."""
        flt = models.Filter(
            must=[models.FieldCondition(key="source", match=models.MatchValue(value=source))],
            must_not=[models.HasIdCondition(has_id=list(keep_ids))] if keep_ids else None,
        )
        await self.client.delete(name, points_selector=models.FilterSelector(filter=flt), wait=True)

    @_retry
    async def hybrid_query(
        self, name: str, dense: list[float], sparse: SparseVec, *, prefetch_k: int, limit: int,
        query_filter: models.Filter | None = None,
    ) -> list[models.ScoredPoint]:
        response = await self.client.query_points(
            collection_name=name,
            prefetch=[
                models.Prefetch(query=dense, using=DENSE, limit=prefetch_k, filter=query_filter),
                models.Prefetch(
                    query=models.SparseVector(indices=sparse.indices, values=sparse.values),
                    using=SPARSE, limit=prefetch_k, filter=query_filter,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            with_payload=True,
            with_vectors=[DENSE],
        )
        return list(response.points)

    async def count(self, name: str) -> int:
        if not await self.collection_exists(name):
            return 0
        return (await self.client.count(name, exact=True)).count

    async def health(self) -> dict[str, Any]:
        collections = await self.client.get_collections()
        return {"collections": [c.name for c in collections.collections]}

    async def close(self) -> None:
        await self.client.close()
