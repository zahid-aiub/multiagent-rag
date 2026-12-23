import pytest

from app.services import Services

pytestmark = pytest.mark.integration


async def test_ingest_creates_one_collection_per_domain(ingested: Services) -> None:
    for name in ("java", "docker", "database"):
        assert await ingested.store.count(ingested.settings.collection_for(name)) > 0


async def test_ingestion_is_idempotent(ingested: Services) -> None:
    col = ingested.settings.collection_for("java")
    before = await ingested.store.count(col)
    await ingested.ingestion.ingest_domain("java")
    assert await ingested.store.count(col) == before


async def test_reingest_removes_stale_chunks(ingested: Services) -> None:
    s = ingested.settings
    path = s.data_dir / "java" / "concurrency.md"
    path.write_text("# Short\n\nOnly one small chunk about Java records now.", encoding="utf-8")
    await ingested.ingestion.ingest_domain("java")
    assert await ingested.store.count(s.collection_for("java")) == 1


async def test_hybrid_retrieval_finds_relevant_chunk(ingested: Services) -> None:
    res = await ingested.retriever.retrieve("what does exit code 137 OOMKilled mean", "docker")
    assert res.has_relevant
    top = res.chunks[0]
    assert top.source == "docker/troubleshooting.html"
    assert "137" in top.text
    assert top.rerank_score is not None and 0 <= top.score <= 1


async def test_retrieval_from_pdf(ingested: Services) -> None:
    res = await ingested.retriever.retrieve("PostgreSQL default isolation level", "database")
    assert res.has_relevant
    assert res.chunks[0].metadata["doc_type"] == "pdf"


async def test_irrelevant_query_returns_nothing(ingested: Services) -> None:
    res = await ingested.retriever.retrieve("banana bread recipe oven", "java")
    assert not res.has_relevant
    assert res.candidates > 0


async def test_missing_collection(services: Services) -> None:
    res = await services.retriever.retrieve("anything", "java")
    assert not res.has_relevant
    assert res.error and "does not exist" in res.error
