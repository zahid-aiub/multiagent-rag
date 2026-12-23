"""Pydantic request and response schemas for the FastAPI endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.llm.usage import UsageSummary
from app.rag.citations import Citation


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=10000, description="User question")
    session_id: str | None = Field(
        default=None,
        max_length=128,
        description="Conversation session id; generated automatically if omitted",
    )


class ChatResponse(BaseModel):
    answer: str
    session_id: str
    trace_id: str
    action: Literal["route", "clarify", "out_of_scope", "blocked"]
    agents: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    usage: UsageSummary = Field(default_factory=UsageSummary)
    latency_ms: float = 0.0
    timings_ms: dict[str, float] = Field(default_factory=dict)


class IngestRequest(BaseModel):
    domains: list[str] | None = Field(
        default=None, description="Subset of domains to ingest; null means all registered"
    )
    recreate: bool = Field(default=False, description="Drop and recreate target collections")


class IngestDomainResult(BaseModel):
    domain: str
    collection: str
    files: int
    chunks: int
    failed_files: list[str]
    duration_s: float


class IngestResponse(BaseModel):
    trace_id: str
    results: list[IngestDomainResult]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str
    environment: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: str
    detail: str
    trace_id: str
