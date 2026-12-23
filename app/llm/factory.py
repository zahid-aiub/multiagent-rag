"""LLM and embedding factories (provider-agnostic, configured via env).

``LLM_MODEL`` / ``EMBEDDING_MODEL`` use the LangChain ``provider:model`` format,
e.g. ``openai:gpt-4.1-mini`` or ``ollama:llama3.1``. Tests can inject fakes via
``set_chat_model_override`` / ``set_embeddings_override``.
"""

from __future__ import annotations

from collections.abc import Callable

from langchain.chat_models import init_chat_model
from langchain.embeddings import init_embeddings
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from app.config import Settings, get_settings

# Providers whose chat classes accept `timeout` and `max_retries` kwargs.
_RETRY_TIMEOUT_PROVIDERS = {"openai", "azure_openai", "anthropic", "google_genai", "mistralai",
                            "groq", "deepseek", "xai", "fireworks", "together"}

_chat_override: Callable[[str], BaseChatModel] | None = None
_embeddings_override: Embeddings | None = None
_chat_cache: dict[tuple[str, float], BaseChatModel] = {}
_embeddings_cache: dict[str, Embeddings] = {}


def set_chat_model_override(factory: Callable[[str], BaseChatModel] | None) -> None:
    """Inject a factory (model_name -> chat model). Used by tests and evaluation."""
    global _chat_override
    _chat_override = factory
    _chat_cache.clear()


def set_embeddings_override(embeddings: Embeddings | None) -> None:
    global _embeddings_override
    _embeddings_override = embeddings
    _embeddings_cache.clear()


def split_model(model: str) -> tuple[str | None, str]:
    if ":" in model:
        provider, name = model.split(":", 1)
        return provider, name
    return None, model


def model_name_only(model: str) -> str:
    return split_model(model)[1]


def extract_text(message: object) -> str:
    """Extract clean plain/markdown text from a LangChain message.

    Handles both plain string ``content`` (OpenAI) and list-of-blocks ``content``
    (Gemini 3.x / Anthropic, e.g. ``[{"type": "text", "text": "...", "extras": ...}]``).
    """
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type", "text") == "text":
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(p for p in parts if p).strip()
    return str(content).strip()


def get_chat_model(
    model: str | None = None, *, temperature: float | None = None,
    settings: Settings | None = None,
) -> BaseChatModel:
    settings = settings or get_settings()
    model = model or settings.llm_model
    temp = settings.llm_temperature if temperature is None else temperature
    if _chat_override is not None:
        return _chat_override(model)
    key = (model, temp)
    if key in _chat_cache:
        return _chat_cache[key]
    provider, _ = split_model(model)
    kwargs: dict[str, object] = {"temperature": temp, "max_tokens": settings.llm_max_tokens}
    if provider in _RETRY_TIMEOUT_PROVIDERS:
        kwargs["timeout"] = settings.llm_timeout_s
        kwargs["max_retries"] = settings.llm_max_retries
    if provider == "openai":
        kwargs["stream_usage"] = True
    llm = init_chat_model(model, **kwargs)
    _chat_cache[key] = llm
    return llm


def get_embeddings(settings: Settings | None = None) -> Embeddings:
    settings = settings or get_settings()
    if _embeddings_override is not None:
        return _embeddings_override
    model = settings.embedding_model
    if model in _embeddings_cache:
        return _embeddings_cache[model]
    provider, _ = split_model(model)
    kwargs: dict[str, object] = {}
    if provider in {"openai", "azure_openai"}:
        kwargs["max_retries"] = settings.llm_max_retries
        kwargs["request_timeout"] = settings.embedding_timeout_s
    emb = init_embeddings(model, **kwargs)
    _embeddings_cache[model] = emb
    return emb
