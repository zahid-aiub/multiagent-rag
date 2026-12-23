"""Cross-encoder reranking (FastEmbed, local ONNX models)."""

from __future__ import annotations

import asyncio
import math
from typing import Protocol


def sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    z = math.exp(x)
    return z / (1.0 + z)


class Reranker(Protocol):
    async def score(self, query: str, documents: list[str]) -> list[float]:
        """Return a relevance score in [0, 1] for each document (same order)."""
        ...


class FastEmbedReranker:
    def __init__(self, model_name: str, cache_dir: str | None = None) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._model = TextCrossEncoder(model_name=model_name, cache_dir=cache_dir)

    async def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []

        def _run() -> list[float]:
            return [sigmoid(float(s)) for s in self._model.rerank(query, documents, batch_size=32)]

        return await asyncio.to_thread(_run)
