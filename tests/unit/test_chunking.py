from pathlib import Path

import pytest
from langchain_core.documents import Document

from app.rag.chunking import DocumentChunker, chunk_id
from app.rag.loaders import load_file


def test_markdown_chunks_have_section_metadata(data_dir: Path) -> None:
    docs = load_file(data_dir / "java" / "concurrency.md", base_dir=data_dir)
    chunks = DocumentChunker(400, 50).split(docs, "java")
    assert len(chunks) >= 2
    sections = {c.metadata["section"] for c in chunks}
    assert "Java Concurrency Notes > Virtual threads" in sections
    assert all(c.metadata["domain"] == "java" for c in chunks)
    assert [c.metadata["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert chunks[0].embedding_text.startswith("Java Concurrency Notes")


def test_chunk_ids_are_deterministic(data_dir: Path) -> None:
    docs = load_file(data_dir / "java" / "concurrency.md", base_dir=data_dir)
    a = DocumentChunker(400, 50).split(docs, "java")
    b = DocumentChunker(400, 50).split(docs, "java")
    assert [c.id for c in a] == [c.id for c in b]
    assert chunk_id("java", "s", 0, "h") != chunk_id("docker", "s", 0, "h")


def test_long_code_block_fences_are_balanced() -> None:
    code = "\n".join(f"int x{i} = {i};" for i in range(200))
    doc = Document(page_content=f"# T\n\n## S\n\n```java\n{code}\n```\n",
                   metadata={"source": "t.md", "title": "T", "doc_type": "markdown"})
    chunks = DocumentChunker(300, 30).split([doc], "java")
    assert len(chunks) > 3
    assert all(c.text.count("```") % 2 == 0 for c in chunks)


def test_pdf_chunks_use_page_section(data_dir: Path) -> None:
    docs = load_file(data_dir / "database" / "basics.pdf", base_dir=data_dir)
    chunks = DocumentChunker(400, 50).split(docs, "database")
    assert chunks[0].metadata["section"] == "page 1"


def test_invalid_overlap() -> None:
    with pytest.raises(ValueError):
        DocumentChunker(100, 100)
