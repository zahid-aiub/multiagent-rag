"""Document loaders for Markdown, HTML and PDF files.

Each loader returns LangChain ``Document`` objects with normalised metadata:
``source`` (path relative to the data dir), ``title``, ``doc_type`` and
optionally ``page`` for PDFs. HTML is converted to Markdown-like text so that
headings and code blocks survive into the chunker.
"""

from __future__ import annotations

import re
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag
from langchain_core.documents import Document
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".md": "markdown", ".markdown": "markdown", ".html": "html",
                        ".htm": "html", ".pdf": "pdf"}


class UnsupportedDocumentError(ValueError):
    pass


def _title_from_markdown(text: str, fallback: str) -> str:
    for line in text.splitlines():
        m = re.match(r"^#\s+(.+?)\s*#*$", line.strip())
        if m:
            return m.group(1).strip()
    return fallback


def _fallback_title(path: Path) -> str:
    return path.stem.replace("_", " ").replace("-", " ").strip().title()


def load_markdown(path: Path, source: str) -> list[Document]:
    text = path.read_text(encoding="utf-8")
    title = _title_from_markdown(text, _fallback_title(path))
    return [Document(page_content=text, metadata={"source": source, "title": title,
                                                  "doc_type": "markdown"})]


# ---------------------------------------------------------------------------
# HTML -> markdown-ish text
# ---------------------------------------------------------------------------
_DROP_TAGS = ("script", "style", "nav", "footer", "header", "noscript", "iframe", "form", "svg")


def _html_to_markdown(node: Tag | NavigableString) -> str:
    if isinstance(node, NavigableString):
        return re.sub(r"\s+", " ", str(node))
    name = node.name or ""
    if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        level = int(name[1])
        return f"\n\n{'#' * level} {node.get_text(' ', strip=True)}\n\n"
    if name == "pre":
        code = node.find("code")
        lang = ""
        target = code if isinstance(code, Tag) else node
        for cls in target.get("class", []) or []:
            if cls.startswith("language-"):
                lang = cls.removeprefix("language-")
        return f"\n\n```{lang}\n{target.get_text().strip(chr(10))}\n```\n\n"
    if name == "code":
        return f"`{node.get_text()}`"
    if name == "br":
        return "\n"
    if name == "li":
        inner = "".join(_html_to_markdown(c) for c in node.children).strip()
        return f"\n- {inner}"
    if name == "table":
        rows = []
        for tr in node.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            rows.append("| " + " | ".join(cells) + " |")
        if rows:
            header_sep = "|" + "---|" * max(1, rows[0].count("|") - 1)
            rows.insert(1, header_sep)
        return "\n\n" + "\n".join(rows) + "\n\n"
    inner = "".join(_html_to_markdown(c) for c in node.children)
    if name in {"p", "div", "section", "article", "ul", "ol", "blockquote", "main", "body"}:
        return f"\n\n{inner.strip()}\n\n"
    return inner


def html_to_text(html: str) -> tuple[str, str | None]:
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.find("title")
    title = title_tag.get_text(strip=True) if title_tag else None
    for tag in soup.find_all(_DROP_TAGS):
        tag.decompose()
    root = soup.body or soup
    text = _html_to_markdown(root)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, title


def load_html(path: Path, source: str) -> list[Document]:
    text, title = html_to_text(path.read_text(encoding="utf-8"))
    title = title or _title_from_markdown(text, _fallback_title(path))
    return [Document(page_content=text, metadata={"source": source, "title": title,
                                                  "doc_type": "html"})]


def load_pdf(path: Path, source: str) -> list[Document]:
    reader = PdfReader(str(path))
    meta_title = None
    if reader.metadata and reader.metadata.title:
        meta_title = str(reader.metadata.title).strip() or None
    title = meta_title or _fallback_title(path)
    docs: list[Document] = []
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue
        docs.append(Document(page_content=text, metadata={"source": source, "title": title,
                                                          "doc_type": "pdf", "page": i}))
    return docs


def load_file(path: Path, base_dir: Path | None = None) -> list[Document]:
    ext = path.suffix.lower()
    doc_type = SUPPORTED_EXTENSIONS.get(ext)
    if doc_type is None:
        raise UnsupportedDocumentError(f"Unsupported file type: {path.name}")
    try:
        source = str(path.relative_to(base_dir)) if base_dir else path.name
    except ValueError:
        source = path.name
    loader = {"markdown": load_markdown, "html": load_html, "pdf": load_pdf}[doc_type]
    return loader(path, source)


def iter_supported_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(p for p in directory.rglob("*")
                  if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)
