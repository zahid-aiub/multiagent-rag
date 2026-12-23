"""Dense + sparse embedding encoders.

* Dense vectors come from any LangChain ``Embeddings`` (configured via env).
* Sparse vectors are BM25 term weights from FastEmbed (``Qdrant/bm25``); Qdrant
  applies the IDF part server-side (``Modifier.IDF``).
* ``HashingSparseEncoder`` is a dependency-free fallback used in tests/offline.
"""

from __future__ import annotations

import asyncio
import re
import zlib
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from langchain_core.embeddings import Embeddings
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from app.observability.logging import get_logger

log = get_logger(__name__)


@dataclass
class SparseVec:
    indices: list[int]
    values: list[float]


class SparseEncoder(Protocol):
    async def embed_documents(self, texts: list[str]) -> list[SparseVec]: ...

    async def embed_query(self, text: str) -> SparseVec: ...


class FastEmbedSparseEncoder:
    """BM25 sparse encoder backed by FastEmbed (runs locally on CPU)."""

    def __init__(self, model_name: str = "Qdrant/bm25", cache_dir: str | None = None) -> None:
        from fastembed import SparseTextEmbedding

        self._model = SparseTextEmbedding(model_name=model_name, cache_dir=cache_dir)

    @staticmethod
    def _convert(e: object) -> SparseVec:
        return SparseVec(indices=e.indices.tolist(), values=e.values.tolist())  # type: ignore[attr-defined]

    async def embed_documents(self, texts: list[str]) -> list[SparseVec]:
        def _run() -> list[SparseVec]:
            return [self._convert(e) for e in self._model.embed(texts, batch_size=64)]

        return await asyncio.to_thread(_run)

    async def embed_query(self, text: str) -> SparseVec:
        def _run() -> SparseVec:
            return self._convert(next(iter(self._model.query_embed(text))))

        return await asyncio.to_thread(_run)


_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "is", "it", "for", "on", "with",
         "how", "what", "do", "i", "my", "can", "be", "this", "that", "are", "as", "by"}


class HashingSparseEncoder:
    """Pure-python term-frequency sparse encoder (hashing trick)."""

    def __init__(self, n_features: int = 2**20) -> None:
        self.n_features = n_features

    def _encode(self, text: str) -> SparseVec:
        tokens = [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOP]
        counts = Counter(zlib.crc32(t.encode()) % self.n_features for t in tokens)
        if not counts:
            return SparseVec(indices=[0], values=[0.0])
        idx = sorted(counts)
        return SparseVec(indices=idx, values=[float(counts[i]) for i in idx])

    async def embed_documents(self, texts: list[str]) -> list[SparseVec]:
        return [self._encode(t) for t in texts]

    async def embed_query(self, text: str) -> SparseVec:
        return self._encode(text)


class DenseEncoder:
    """Retrying async wrapper around a LangChain ``Embeddings`` instance."""

    def __init__(self, embeddings: Embeddings, batch_size: int = 64, max_attempts: int = 3):
        self._emb = embeddings
        self.batch_size = batch_size
        self._max_attempts = max_attempts
        self._dim: int | None = None

    async def _with_retry(self, fn, *args):  # type: ignore[no-untyped-def]
        @retry(stop=stop_after_attempt(self._max_attempts),
               wait=wait_exponential_jitter(initial=0.5, max=8), reraise=True)
        async def _call():  # type: ignore[no-untyped-def]
            return await fn(*args)

        return await _call()

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            vectors.extend(await self._with_retry(self._emb.aembed_documents, batch))
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        return await self._with_retry(self._emb.aembed_query, text)  # type: ignore[no-any-return]

    async def dimension(self) -> int:
        if self._dim is None:
            self._dim = len(await self.embed_query("dimension probe"))
        return self._dim
