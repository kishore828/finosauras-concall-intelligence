"""PDF extraction, cleaning, speaker segmentation and verification."""

from app.extract.clean import clean_pages, repeated_lines
from app.extract.pdf_text import extract_pages
from app.extract.speakers import segment_pages
from app.extract.verify import verify_transcript
from tests.pdf_helpers import make_transcript_pdf


def _page_texts(pages, cleaned=None):
    texts = cleaned if cleaned is not None else [page.text for page in pages]
    return [
        type(pages[0])(number=index + 1, text=text, width=0, height=0)
        for index, text in enumerate(texts)
    ]


def test_extraction_reads_text(tmp_path):
    pdf = make_transcript_pdf(tmp_path / "t.pdf")
    pages = extract_pages(pdf)
    assert len(pages) == 3
    joined = "\n".join(page.text for page in pages)
    assert "INR 1,450 crore" in joined
    assert "Alice CFO" in joined


def test_cleaning_removes_headers_and_page_numbers(tmp_path):
    pdf = make_transcript_pdf(tmp_path / "t.pdf")
    pages = extract_pages(pdf)
    raw = [page.text for page in pages]
    cleaned = clean_pages(raw)
    joined = "\n".join(cleaned)
    assert "Page 1 of 3" not in joined
    # the repeated header is dropped on later pages
    assert joined.count("Test Corp — Earnings Call Transcript") <= 1
    assert "INR 1,450 crore" in joined


def test_repeated_lines_detection(tmp_path):
    pdf = make_transcript_pdf(tmp_path / "t.pdf", pages=4)
    raw = [page.text for page in extract_pages(pdf)]
    repeated = repeated_lines(raw)
    assert any("earnings call transcript" in key for key in repeated)


def test_speaker_segmentation(tmp_path):
    pdf = make_transcript_pdf(
        tmp_path / "t.pdf", speakers=["Moderator", "Alice CFO", "Bob Analyst"], pages=3
    )
    pages = extract_pages(pdf)
    cleaned = clean_pages([page.text for page in pages])
    result = segment_pages(_page_texts(pages, cleaned))
    assert result.speaker_count >= 2
    speakers = {turn.speaker for turn in result.turns}
    assert {"Moderator", "Alice CFO"} <= speakers
    kinds = {turn.kind.value for turn in result.turns}
    assert "moderator" in kinds


def test_turns_carry_page_ranges(tmp_path):
    pdf = make_transcript_pdf(tmp_path / "t.pdf", pages=3)
    pages = extract_pages(pdf)
    cleaned = clean_pages([page.text for page in pages])
    result = segment_pages(_page_texts(pages, cleaned))
    assert all(turn.page_start >= 1 for turn in result.turns)
    assert all(turn.page_end >= turn.page_start for turn in result.turns)


def test_verify_accepts_transcript(tmp_path):
    pdf = make_transcript_pdf(tmp_path / "t.pdf")
    pages = extract_pages(pdf)
    cleaned = clean_pages([page.text for page in pages])
    result = verify_transcript(_page_texts(pages, cleaned))
    assert result.ok, result.reason
    assert result.signals["keyword_hits"] >= 2


def test_verify_rejects_non_transcript(tmp_path):
    import pymupdf

    path = tmp_path / "notcall.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((50, 60), "Loss of Share Certificate - Reg 39(3) details enclosed", fontsize=11)
    document.save(str(path))
    document.close()
    pages = extract_pages(path)
    result = verify_transcript(pages)
    assert not result.ok


def test_column_ordering_stitched(tmp_path):
    pdf = make_transcript_pdf(tmp_path / "t.pdf", two_column=True, pages=1)
    pages = extract_pages(pdf)
    assert pages[0].column_count >= 1
    joined = pages[0].text
    assert "Revenue was INR 1,450 crore" in joined
