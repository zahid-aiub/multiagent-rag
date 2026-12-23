"""Deterministic test doubles (no network, no model downloads)."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

_TOKEN = re.compile(r"[a-z0-9]+")


class HashingEmbeddings(Embeddings):
    """Bag-of-words hashed embeddings: cosine similarity reflects lexical overlap."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in _TOKEN.findall(text.lower()):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            vec[h % self.dim] += 1.0 if (h >> 8) % 2 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class KeywordReranker:
    """Scores documents by query-term overlap; returns values in [0, 1]."""

    async def score(self, query: str, documents: list[str]) -> list[float]:
        q = set(_TOKEN.findall(query.lower()))
        out = []
        for d in documents:
            terms = set(_TOKEN.findall(d.lower()))
            out.append(len(q & terms) / len(q) if q else 0.0)
        return out


Responder = Callable[[Sequence[BaseMessage], dict[str, Any]], str | dict[str, Any] | AIMessage]


class ScriptedChatModel(BaseChatModel):
    """Chat model whose reply is computed by a python function.

    ``responder(messages, kwargs)`` may return a string (content), a dict (used as
    the arguments of a tool call when structured output is requested) or an
    ``AIMessage``. Every call is recorded in ``calls``.
    """

    responder: Any
    calls: list[list[BaseMessage]] = []
    model_name: str = "scripted-model"

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Any:  # noqa: D401
        from langchain_core.utils.function_calling import convert_to_openai_tool

        names = [convert_to_openai_tool(t)["function"]["name"] for t in tools]
        return self.bind(tool_names=names, **{k: v for k, v in kwargs.items()
                                              if k in {"tool_choice"}})

    def _make(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
        self.calls.append(list(messages))
        out = self.responder(messages, kwargs)
        if isinstance(out, AIMessage):
            msg = out
        elif isinstance(out, dict):
            tool_name = (kwargs.get("tool_names") or ["output"])[0]
            msg = AIMessage(content="", tool_calls=[{"name": tool_name, "args": out,
                                                     "id": "call_1", "type": "tool_call"}])
        else:
            msg = AIMessage(content=str(out))
        prompt_tokens = sum(len(str(m.content).split()) for m in messages)
        completion_tokens = max(1, len(str(msg.content).split()))
        msg.usage_metadata = {"input_tokens": prompt_tokens, "output_tokens": completion_tokens,
                              "total_tokens": prompt_tokens + completion_tokens}
        msg.response_metadata = {"model_name": self.model_name}
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def _generate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                  run_manager: CallbackManagerForLLMRun | None = None,
                  **kwargs: Any) -> ChatResult:
        return self._make(messages, **kwargs)

    async def _agenerate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                         run_manager: AsyncCallbackManagerForLLMRun | None = None,
                         **kwargs: Any) -> ChatResult:
        return self._make(messages, **kwargs)
