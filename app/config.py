"""Application configuration loaded from environment variables / .env.

All tunables live here so that behaviour can be changed without code edits.
Secrets (API keys) are only ever read from the environment.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # --- App ---------------------------------------------------------------
    app_name: str = "multi-agent-rag"
    environment: Literal["dev", "test", "prod"] = "dev"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    admin_api_key: SecretStr | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # --- Logging -----------------------------------------------------------
    log_level: str = "INFO"
    log_json: bool = True
    log_dir: Path = Path("logs")
    log_file: str = "app.log"
    log_max_bytes: int = 10 * 1024 * 1024
    log_backup_count: int = 5

    # --- LLM / embeddings (provider-agnostic, "provider:model") -------------
    llm_model: str = "google_genai:gemini-3.5-flash-lite"
    router_model: str | None = None  # defaults to llm_model
    judge_model: str | None = None  # defaults to llm_model (groundedness check)
    llm_temperature: float = 0.1
    llm_timeout_s: float = 60.0
    llm_max_retries: int = 3
    llm_max_tokens: int = 1500
    embedding_model: str = "google_genai:models/gemini-embedding-001"
    embedding_timeout_s: float = 30.0
    # USD per 1M tokens: {"gpt-4.1-mini": {"input": 0.4, "output": 1.6}}
    model_pricing_json: str = ""

    # --- Qdrant ------------------------------------------------------------
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: SecretStr | None = None
    qdrant_timeout_s: int = 30
    collection_prefix: str = "kb_"

    # --- RAG ---------------------------------------------------------------
    data_dir: Path = Path("data")
    chunk_size: int = 1000
    chunk_overlap: int = 150
    sparse_model: str = "Qdrant/bm25"
    reranker_enabled: bool = True
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    fastembed_cache_dir: Path | None = None
    retrieval_prefetch_k: int = 20
    retrieval_top_k: int = 5
    # Minimum relevance (0..1). With reranker: sigmoid(cross-encoder logit);
    # without reranker: RRF fused score is not comparable, so dense cosine is used.
    min_relevance: float = 0.2

    # --- Orchestration -----------------------------------------------------
    max_handoffs: int = 3
    request_timeout_s: float = 120.0
    max_history_messages: int = 12
    memory_backend: Literal["sqlite", "memory"] = "sqlite"
    checkpoint_db_path: Path = Path("storage/checkpoints.sqlite")

    # --- Guardrails --------------------------------------------------------
    max_input_chars: int = 4000
    min_input_chars: int = 2
    groundedness_check_enabled: bool = True
    groundedness_threshold: float = 0.6
    injection_llm_check_enabled: bool = False
    block_on_pii: bool = False  # False = mask PII and continue

    # --- Observability -----------------------------------------------------
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    otel_exporter_otlp_endpoint: str | None = None
    otel_console_export: bool = False
    service_name: str = "multi-agent-rag-api"

    @field_validator("log_level")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()

    @property
    def effective_router_model(self) -> str:
        return self.router_model or self.llm_model

    @property
    def effective_judge_model(self) -> str:
        return self.judge_model or self.llm_model

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)

    @property
    def model_pricing(self) -> dict[str, dict[str, float]]:
        if not self.model_pricing_json:
            return {}
        try:
            data = json.loads(self.model_pricing_json)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def collection_for(self, domain: str) -> str:
        return f"{self.collection_prefix}{domain}"


@lru_cache
def get_settings() -> Settings:
    load_dotenv(override=False)
    return Settings()
