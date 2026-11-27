"""Layout-aware PDF text extraction (PyMuPDF, dict mode, column ordering).

Concall transcripts are frequently two-column; naive top-left sorting scrambles
them. Block bboxes are clustered into columns by horizontal gaps, then blocks
are ordered by (column, y, x) so reading order follows human reading.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf


@dataclass
class PageText:
    number: int  # 1-based
    text: str
    width: float
    height: float
    column_count: int = 1


def _column_boundaries(blocks: list[dict], page_width: float) -> list[float]:
    """Detect column boundaries from horizontal gaps between block edges."""

    rights: list[float] = []
    lefts: list[float] = []
    for block in blocks:
        bbox = block.get("bbox")
        if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
            lefts.append(float(bbox[0]))
            rights.append(float(bbox[2]))
    boundaries: list[float] = []
    gap_threshold = max(60.0, page_width * 0.12)
    for right in sorted(rights):
        for left in sorted(lefts):
            if left - right > gap_threshold and all(
                abs(left - existing) > 40.0 for existing in boundaries
            ):
                boundaries.append(left)
    return sorted(boundaries)


def _column_index(x0: float, boundaries: list[float]) -> int:
    return sum(1 for boundary in boundaries if x0 >= boundary)


def extract_page(page: pymupdf.Page) -> PageText:
    info = page.get_text("dict")
    entries: list[tuple[int, float, float, str]] = []

    usable_blocks = [
        block
        for block in info.get("blocks", [])
        if block.get("type") == 0 and block.get("lines")
    ]
    boundaries = _column_boundaries(usable_blocks, page.rect.width) if usable_blocks else []

    for block in usable_blocks:
        x0, y0 = float(block["bbox"][0]), float(block["bbox"][1])
        column = _column_index(x0, boundaries)
        lines: list[str] = []
        for line in block["lines"]:
            spans = line.get("spans", [])
            text = "".join(span.get("text", "") for span in spans).strip()
            if text:
                lines.append(text)
        if lines:
            entries.append((column, y0, x0, "\n".join(lines)))

    entries.sort(key=lambda item: (item[0], round(item[1], 1), item[2]))
    text = "\n".join(entry[3] for entry in entries)
    return PageText(
        number=page.number + 1,
        text=text,
        width=page.rect.width,
        height=page.rect.height,
        column_count=len(boundaries) + 1 if boundaries else 1,
    )


def extract_pages(path: str | Path) -> list[PageText]:
    """Extract text page by page with column-aware ordering."""

    document = pymupdf.open(str(path))
    try:
        return [extract_page(document[i]) for i in range(len(document))]
    finally:
        document.close()


def extract_document(path: str | Path) -> tuple[str, list[PageText]]:
    """Return joined raw text (with page markers) and the per-page texts."""

    pages = extract_pages(path)
    joined = "\n\n".join(f"[[page {page.number}]]\n{page.text}" for page in pages)
    return joined, pages
