"""Chunking behaviour and OCR fallback."""

import pytest

from app.extract.chunking import build_chunks, chunk_from_plain_text, chunk_turns
from app.extract.clean import clean_pages
from app.extract.ocr import extract_with_ocr_fallback, page_needs_ocr
from app.extract.pdf_text import PageText, extract_pages
from app.extract.speakers import Turn
from tests.pdf_helpers import make_image_only_pdf, make_transcript_pdf


def _turn(name: str, text: str, page: int) -> Turn:
    return Turn(speaker=name, role=None, text=text, page_start=page, page_end=page)


def test_chunk_turns_respects_budget():
    turns = [
        _turn(f"Speaker {index}", "word " * 400, page=index + 1)
        for index in range(6)
    ]
    chunks = chunk_turns(turns, max_chars=2500)
    assert len(chunks) >= 6
    assert all(len(chunk.text) <= 2900 for chunk in chunks)
    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))


def test_chunk_pages_attribution():
    turns = [
        _turn("Moderator", "welcome", 1),
        _turn("CFO", "revenue grew", 2),
        _turn("Analyst", "question about margin", 3),
    ]
    chunks = chunk_turns(turns, max_chars=5000)
    assert len(chunks) == 1
    assert chunks[0].pages == [1, 2, 3]
    assert set(chunks[0].speakers) == {"Moderator", "CFO", "Analyst"}


def test_long_turn_split_at_paragraphs():
    long_text = "\n\n".join(f"Paragraph {index} " + "x " * 200 for index in range(5))
    chunks = chunk_turns([_turn("CEO", long_text, 1)], max_chars=1500)
    assert len(chunks) >= 2


def test_qa_section_labelling():
    turns = [_turn("Moderator", "opening remarks", 1)]
    chunks = chunk_turns(turns, max_chars=2000)
    chunks[0].text = chunks[0].text + "\n\nQ&A\nmore text"
    from app.extract.chunking import _label_sections

    _label_sections(chunks)
    assert chunks[0].section == "qa"


def test_fallback_plain_text_chunking(tmp_path):
    pdf = make_transcript_pdf(tmp_path / "t.pdf")
    pages = extract_pages(pdf)
    cleaned = [page.text for page in pages]
    joined = "\n".join(cleaned)
    page_texts = [
        PageText(number=index + 1, text=text, width=0, height=0)
        for index, text in enumerate(cleaned)
    ]
    chunks = chunk_from_plain_text(joined, page_texts, max_chars=2000)
    assert len(chunks) >= 2
    assert all(chunk.pages for chunk in chunks)


def test_build_chunks_dispatch(tmp_path):
    pdf = make_transcript_pdf(tmp_path / "t.pdf", speakers=["Moderator", "CFO", "Analyst A"])
    pages = extract_pages(pdf)
    cleaned = clean_pages([page.text for page in pages])
    from app.extract.speakers import segment_pages

    segmentation = segment_pages(
        [
            PageText(number=i + 1, text=t, width=0, height=0)
            for i, t in enumerate(cleaned)
        ]
    )
    chunks, by_turns = build_chunks(segmentation, cleaned)
    assert by_turns is True
    assert chunks


def test_ocr_fallback_on_image_pdf(tmp_path):
    pytest.importorskip("pytesseract")
    import shutil

    if not shutil.which("tesseract"):
        pytest.skip("tesseract binary not installed")
    pdf = make_image_only_pdf(tmp_path / "scan.pdf")
    from app.extract.pdf_text import extract_pages

    pages = extract_pages(pdf)
    assert all(page_needs_ocr(page) for page in pages)
    updated, outcome = extract_with_ocr_fallback(pdf, pages)
    assert outcome.mode in {"ocr", "hybrid"}
    assert outcome.pages_ocrd
    joined = "\n".join(page.text for page in updated)
    assert "revenue grew" in joined.lower()
