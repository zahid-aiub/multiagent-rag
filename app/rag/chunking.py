"""Structure-aware chunking.

Markdown/HTML documents are first split on headings (keeping the heading path
as ``section`` metadata) and then by size with a recursive splitter that
prefers to break between code blocks and paragraphs. PDFs are split by size per
page.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from typing import Any

from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

_HEADERS = [("#", "h1"), ("##", "h2"), ("###", "h3")]
_SEPARATORS = ["\n```\n\n", "\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""]
CHUNK_NAMESPACE = uuid.UUID("5b1d2f3e-8a6c-4c1e-9a77-2f0d3c6b9e41")


@dataclass
class Chunk:
    id: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def embedding_text(self) -> str:
        """Text used for embedding: title/section context + chunk body."""
        heading = " › ".join(
            x for x in (self.metadata.get("title"), self.metadata.get("section")) if x
        )
        return f"{heading}\n\n{self.text}" if heading else self.text


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def chunk_id(domain: str, source: str, index: int, digest: str) -> str:
    return str(uuid.uuid5(CHUNK_NAMESPACE, f"{domain}|{source}|{index}|{digest}"))


def _section_path(meta: dict[str, Any]) -> str:
    return " > ".join(meta[k] for k in ("h1", "h2", "h3") if meta.get(k))


def _balance_code_fences(text: str) -> str:
    """Close an unterminated code fence produced by a size split."""
    if text.count("```") % 2 == 1:
        return text + "\n```"
    return text


class DocumentChunker:
    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 150) -> None:
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self._header_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=_HEADERS, strip_headers=False
        )
        self._size_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=_SEPARATORS,
            keep_separator=True,
        )

    def split(self, docs: list[Document], domain: str) -> list[Chunk]:
        chunks: list[Chunk] = []
        per_source_index: dict[str, int] = {}
        for doc in docs:
            base_meta = dict(doc.metadata)
            source = base_meta["source"]
            if base_meta.get("doc_type") in {"markdown", "html"}:
                sections = self._header_splitter.split_text(doc.page_content)
                pieces: list[tuple[str, str]] = []
                for sec in sections:
                    section = _section_path(sec.metadata)
                    for part in self._size_splitter.split_text(sec.page_content):
                        pieces.append((part, section))
            else:
                section = f"page {base_meta['page']}" if base_meta.get("page") else ""
                pieces = [(p, section) for p in self._size_splitter.split_text(doc.page_content)]

            for text, section in pieces:
                text = _balance_code_fences(text.strip())
                if len(text) < 20:
                    continue
                idx = per_source_index.get(source, 0)
                per_source_index[source] = idx + 1
                digest = content_hash(text)
                meta = {
                    **base_meta,
                    "domain": domain,
                    "section": section,
                    "chunk_index": idx,
                    "content_hash": digest,
                }
                chunks.append(Chunk(id=chunk_id(domain, source, idx, digest), text=text,
                                    metadata=meta))
        return chunks
