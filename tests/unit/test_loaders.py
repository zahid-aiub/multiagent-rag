from pathlib import Path

import pytest

from app.rag.loaders import UnsupportedDocumentError, html_to_text, iter_supported_files, load_file


def test_markdown_title_and_metadata(data_dir: Path) -> None:
    docs = load_file(data_dir / "java" / "concurrency.md", base_dir=data_dir)
    assert len(docs) == 1
    md = docs[0].metadata
    assert md["title"] == "Java Concurrency Notes"
    assert md["source"] == "java/concurrency.md"
    assert md["doc_type"] == "markdown"


def test_html_is_converted_to_markdown(data_dir: Path) -> None:
    docs = load_file(data_dir / "docker" / "troubleshooting.html", base_dir=data_dir)
    text = docs[0].page_content
    assert docs[0].metadata["title"] == "Docker Troubleshooting"
    assert "## Exit code 137" in text
    assert "```bash" in text and "docker inspect" in text
    assert "alert(" not in text  # scripts removed
    assert "| 137 | SIGKILL |" in text


def test_html_to_text_without_title() -> None:
    text, title = html_to_text("<body><h2>Hi</h2><p>a <code>x</code></p><ul><li>one</li></ul>")
    assert title is None
    assert "## Hi" in text and "`x`" in text and "- one" in text


def test_pdf_pages(data_dir: Path) -> None:
    docs = load_file(data_dir / "database" / "basics.pdf", base_dir=data_dir)
    assert docs and docs[0].metadata["page"] == 1
    assert docs[0].metadata["title"] == "Database Basics"
    assert "READ COMMITTED" in docs[0].page_content


def test_unsupported_extension(tmp_path: Path) -> None:
    p = tmp_path / "x.docx"
    p.write_text("x")
    with pytest.raises(UnsupportedDocumentError):
        load_file(p)


def test_iter_supported_files(data_dir: Path) -> None:
    (data_dir / "java" / "notes.txt").write_text("ignored")
    files = iter_supported_files(data_dir)
    assert {f.suffix for f in files} == {".md", ".html", ".pdf"}
    assert iter_supported_files(data_dir / "missing") == []
