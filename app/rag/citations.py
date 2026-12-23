"""Citation formatting and context building.

Retrieved chunks are wrapped in ``<document>`` tags with an ``id`` the model
must cite as ``[id]``. Content is escaped so a document can never close its own
tag and inject text outside the data block.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from app.rag.retriever import RetrievedChunk

_CITE_RE = re.compile(r"\[(\d{1,3})\]")


class Citation(BaseModel):
    id: int
    source: str
    title: str | None = None
    section: str | None = None
    page: int | None = None
    domain: str | None = None
    score: float = 0.0
    snippet: str = ""

    def label(self) -> str:
        parts = [self.title or self.source]
        if self.section:
            parts.append(self.section)
        if self.page:
            parts.append(f"p. {self.page}")
        return " — ".join(parts) + f" ({self.source})"


def _escape(text: str) -> str:
    return re.sub(r"</?\s*document", lambda m: m.group(0).replace("<", "&lt;"), text,
                  flags=re.IGNORECASE)


def _attr(value: Any) -> str:
    return str(value).replace('"', "'").replace("\n", " ")


def build_context(chunks: list[RetrievedChunk], start_id: int = 1) -> tuple[str, list[Citation]]:
    blocks: list[str] = []
    citations: list[Citation] = []
    for offset, c in enumerate(chunks):
        cid = start_id + offset
        md = c.metadata
        citations.append(Citation(
            id=cid, source=c.source, title=md.get("title"), section=md.get("section") or None,
            page=md.get("page"), domain=md.get("domain"), score=round(c.score, 4),
            snippet=c.text[:240],
        ))
        attrs = f'id="{cid}" source="{_attr(c.source)}" title="{_attr(md.get("title", ""))}"'
        if md.get("section"):
            attrs += f' section="{_attr(md["section"])}"'
        blocks.append(f"<document {attrs}>\n{_escape(c.text)}\n</document>")
    return "\n\n".join(blocks), citations


def cited_ids(answer: str) -> set[int]:
    return {int(m) for m in _CITE_RE.findall(answer)}


def remap_citations(answer: str, mapping: dict[int, int]) -> str:
    """Rewrite ``[old]`` markers to ``[new]`` according to ``mapping``."""
    return _CITE_RE.sub(lambda m: f"[{mapping.get(int(m.group(1)), int(m.group(1)))}]", answer)


def filter_used(answer: str, citations: list[Citation]) -> list[Citation]:
    used = cited_ids(answer)
    return [c for c in citations if c.id in used]
