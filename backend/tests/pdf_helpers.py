"""Helpers to build synthetic PDFs for extraction tests."""

from __future__ import annotations

from pathlib import Path

import pymupdf


def make_transcript_pdf(
    path: str | Path,
    *,
    speakers: list[str] | None = None,
    pages: int = 3,
    header: str = "Test Corp — Earnings Call Transcript",
    two_column: bool = False,
) -> Path:
    """Create a small synthetic concall transcript PDF."""

    speakers = speakers or ["Moderator", "Alice CFO", "Bob Analyst"]
    document = pymupdf.open()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    width, height = 842 if two_column else 595, 842  # A4 landscape-ish for columns
    for page_number in range(pages):
        page = document.new_page(width=width, height=height)
        y = 40
        page.insert_text((50, y), header, fontsize=10)
        y += 30
        page.insert_text((width - 90, height - 30), f"Page {page_number + 1} of {pages}", fontsize=9)
        turn_index = page_number % len(speakers)
        body = (
            f"{speakers[turn_index]}: Thank you for joining the Q2 FY27 earnings call. "
            f"Revenue was INR 1,450 crore, up 11.8% vis-a-vis Q2 FY26. "
            f"We expect strong demand in H2 FY27 and continued margin tailwinds. "
            f"(Segment note {page_number + 1}: regional growth figures vary.) "
        ) * 3
        if two_column:
            lines = [body[i : i + 45] for i in range(0, len(body), 45)]
            half = len(lines) // 2
            for index, line in enumerate(lines[:half]):
                page.insert_text((50, y + index * 14), line, fontsize=10)
            for index, line in enumerate(lines[half:]):
                page.insert_text((width / 2 + 20, 70 + index * 14), line, fontsize=10)
        else:
            for offset, chunk in enumerate([body[i : i + 80] for i in range(0, len(body), 80)]):
                page.insert_text((50, y + offset * 14), chunk, fontsize=10)
    document.save(str(path))
    document.close()
    return Path(path)


def make_image_only_pdf(path: str | Path) -> Path:
    """A PDF whose page is a rendered image of text (needs OCR)."""

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (600, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.text((30, 30), "Scanned transcript page: revenue grew 11.8% YoY", fill="black")
    pdf_path = Path(path)
    image.save(str(pdf_path), "PDF", resolution=100)
    return pdf_path
