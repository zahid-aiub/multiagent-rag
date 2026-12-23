"""Health, readiness, and admin ingestion endpoints."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Header, HTTPException, Request

from app.api.schemas import HealthResponse, IngestDomainResult, IngestRequest, IngestResponse
from app.observability.context import get_trace_id, new_trace_id

router = APIRouter(tags=["admin"])


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        service=settings.service_name,
        environment=settings.environment,
        details={"agents": request.app.state.services.registry.names()},
    )


@router.get("/ready", response_model=HealthResponse)
async def ready(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    services = request.app.state.services
    try:
        qdrant = await services.store.health()
        collections = set(qdrant.get("collections", []))
        expected = {settings.collection_for(n) for n in services.registry.names()}
        missing = sorted(expected - collections)
        status = "ok" if not missing else "degraded"
        return HealthResponse(
            status=status,
            service=settings.service_name,
            environment=settings.environment,
            details={"qdrant": "connected", "collections": sorted(collections), "missing": missing},
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Qdrant unavailable: {exc}") from exc


@router.post("/v1/ingest", response_model=IngestResponse)
async def trigger_ingest(
    payload: IngestRequest,
    request: Request,
    x_admin_key: str | None = Header(default=None),
) -> IngestResponse:
    settings = request.app.state.settings
    expected = settings.admin_api_key.get_secret_value() if settings.admin_api_key else None
    if not expected:
        raise HTTPException(status_code=403, detail="Admin ingestion endpoint is disabled")
    if not x_admin_key or not secrets.compare_digest(x_admin_key, expected):
        raise HTTPException(status_code=401, detail="Invalid X-Admin-Key")

    services = request.app.state.services
    valid = services.registry.names()
    domains = payload.domains or valid
    unknown = [d for d in domains if d not in valid]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown domain(s): {unknown}")

    stats = await services.ingestion.ingest_all(domains, recreate=payload.recreate)
    trace_id = getattr(request.state, "trace_id", None) or get_trace_id() or new_trace_id()
    return IngestResponse(
        trace_id=trace_id,
        results=[IngestDomainResult(**s.__dict__) for s in stats],
    )
