"""Document extraction: PDF text, cleaning, speakers, OCR, chunking, verification."""

from app.extract.chunking import Chunk, build_chunks, chunk_from_plain_text, chunk_turns
from app.extract.clean import clean_pages, clean_text, repeated_lines
from app.extract.ocr import OcrOutcome, OcrUnavailableError, extract_with_ocr_fallback
from app.extract.pdf_text import PageText, extract_document, extract_pages
from app.extract.speakers import SegmentResult, SpeakerKind, Turn, segment_pages
from app.extract.verify import VerifyResult, verify_transcript

__all__ = [
    "Chunk",
    "OcrOutcome",
    "OcrUnavailableError",
    "PageText",
    "SegmentResult",
    "SpeakerKind",
    "Turn",
    "VerifyResult",
    "build_chunks",
    "chunk_from_plain_text",
    "chunk_turns",
    "clean_pages",
    "clean_text",
    "extract_document",
    "extract_pages",
    "extract_with_ocr_fallback",
    "repeated_lines",
    "segment_pages",
    "verify_transcript",
]
