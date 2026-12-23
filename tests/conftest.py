from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.config import Settings
from app.rag.embeddings import HashingSparseEncoder
from app.rag.vectorstore import create_qdrant_client
from app.services import Services, build_services
from tests.fakes import HashingEmbeddings, KeywordReranker

JAVA_MD = """# Java Concurrency Notes

## Virtual threads

Virtual threads were finalized in Java 21. Create them with
Executors.newVirtualThreadPerTaskExecutor(). They are cheap and ideal for blocking IO.

```java
try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
    executor.submit(() -> fetch(url));
}
```

## HashMap

HashMap has a default initial capacity of 16 and a load factor of 0.75.
"""

DOCKER_HTML = """<html><head><title>Docker Troubleshooting</title>
<script>alert('x')</script></head><body>
<h1>Docker Troubleshooting</h1>
<h2>Exit code 137</h2>
<p>Exit code 137 means the container received SIGKILL, usually because it was OOMKilled
by the kernel when it exceeded its memory limit.</p>
<pre><code class="language-bash">docker inspect --format '{{.State.OOMKilled}}' app</code></pre>
<h2>Port already allocated</h2>
<p>Another process is listening on the published host port. Change the host port mapping.</p>
<table><tr><th>Code</th><th>Meaning</th></tr><tr><td>137</td><td>SIGKILL</td></tr></table>
</body></html>"""

DB_PDF_LINES = [
    "PostgreSQL uses READ COMMITTED as its default transaction isolation level.",
    "A composite index on (a, b) can serve queries filtering on a, or on a and b,",
    "following the leftmost prefix rule.",
]


def _make_pdf(path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("Database Basics")
    y = 800
    for line in DB_PDF_LINES:
        c.drawString(40, y, line)
        y -= 20
    c.showPage()
    c.save()


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    (root / "java").mkdir(parents=True)
    (root / "docker").mkdir()
    (root / "database").mkdir()
    (root / "java" / "concurrency.md").write_text(JAVA_MD, encoding="utf-8")
    (root / "docker" / "troubleshooting.html").write_text(DOCKER_HTML, encoding="utf-8")
    _make_pdf(root / "database" / "basics.pdf")
    return root


@pytest.fixture
def settings(tmp_path: Path, data_dir: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        data_dir=data_dir,
        log_dir=tmp_path / "logs",
        llm_model="fake:scripted",
        embedding_model="fake:hashing",
        memory_backend="memory",
        chunk_size=400,
        chunk_overlap=50,
        min_relevance=0.15,
        reranker_enabled=True,
        groundedness_check_enabled=True,
        langfuse_public_key=None,
        langfuse_secret_key=None,
        model_pricing_json='{"scripted-model": {"input": 1.0, "output": 2.0}}',
    )


@pytest.fixture
async def services(settings: Settings) -> AsyncIterator[Services]:
    svc = build_services(
        settings,
        client=create_qdrant_client(settings, location=":memory:"),
        embeddings=HashingEmbeddings(),
        sparse=HashingSparseEncoder(),
        reranker=KeywordReranker(),
    )
    yield svc
    await svc.aclose()


@pytest.fixture
async def ingested(services: Services) -> Services:
    await services.ingestion.ingest_all(services.registry.names())
    return services
