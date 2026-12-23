"""Generate sample PDF knowledge-base documents from plain-text sources.

Source format (in ``scripts/pdf_sources/<domain>/<name>.txt``):
- Line 1: document title (also written to PDF metadata ``title``)
- Lines starting with ``## ``: section heading
- Lines starting with 4 spaces: grouped into monospace code blocks
- Other non-empty lines: body paragraphs
"""

from __future__ import annotations

import argparse
from html import escape
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer


def build_pdf(src: Path, dst: Path) -> None:
    lines = src.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ValueError(f"Empty source file: {src}")

    title = lines[0].strip()
    body = lines[1:]

    dst.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(dst),
        pagesize=A4,
        title=title,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    )
    styles = getSampleStyleSheet()
    code_style = ParagraphStyle(
        "CodeBlock",
        parent=styles["Code"],
        fontName="Courier",
        fontSize=8.5,
        leading=11,
        leftIndent=8,
    )

    story: list[object] = [Paragraph(escape(title), styles["Title"]), Spacer(1, 6)]
    code_buf: list[str] = []

    def flush_code() -> None:
        if code_buf:
            story.append(Preformatted("\n".join(code_buf), code_style))
            story.append(Spacer(1, 6))
            code_buf.clear()

    for line in body:
        if line.startswith("    "):
            code_buf.append(line[4:])
            continue
        flush_code()
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("## "):
            story.append(Spacer(1, 6))
            story.append(Paragraph(escape(stripped[3:]), styles["Heading2"]))
            story.append(Spacer(1, 3))
        else:
            story.append(Paragraph(escape(stripped), styles["BodyText"]))
            story.append(Spacer(1, 4))
    flush_code()

    doc.build(story)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=Path("scripts/pdf_sources"))
    parser.add_argument("--out", type=Path, default=Path("data"))
    args = parser.parse_args()

    sources = sorted(args.src.rglob("*.txt"))
    if not sources:
        raise SystemExit(f"No .txt sources found under {args.src}")
    for src in sources:
        rel = src.relative_to(args.src).with_suffix(".pdf")
        dst = args.out / rel
        build_pdf(src, dst)
        print(f"Generated {dst}")


if __name__ == "__main__":
    main()
