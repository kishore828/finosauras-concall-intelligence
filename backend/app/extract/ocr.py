"""OCR fallback for scanned or image-only transcript pages (bonus feature).

Pages with (almost) no extractable text are rasterised and run through
tesseract. When tesseract is unavailable the caller records ``needs_ocr``
instead of failing the whole filing.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
import pytesseract
from PIL import Image

from ..core.logging import get_logger
from .pdf_text import PageText

logger = get_logger(__name__)

OCR_DPI = 200
DEFAULT_LANG = "eng"
MIN_TEXT_CHARS = 40


class OcrUnavailableError(RuntimeError):
    """OCR is needed but tesseract is not installed in this environment."""


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


@dataclass
class OcrOutcome:
    pages_ocrd: list[int] = field(default_factory=list)
    mode: str = "pymupdf"  # "pymupdf" | "ocr" | "hybrid"
    lang: str = DEFAULT_LANG


def render_page(page: pymupdf.Page, dpi: int = OCR_DPI) -> Image.Image:
    """Rasterise a PyMuPDF page to a PIL image."""

    pixmap = page.get_pixmap(dpi=dpi, alpha=False)
    if pixmap.colorspace is not None and pixmap.colorspace.n != 3:
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)
    mode = "RGB" if pixmap.n >= 3 else "L"
    return Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)


def ocr_page(raster: Image.Image, lang: str = DEFAULT_LANG) -> str:
    return pytesseract.image_to_string(raster, lang=lang)


def page_needs_ocr(page_text: PageText, images_on_page: int = 0) -> bool:
    """A page needs OCR when text extraction found almost nothing."""

    return len(page_text.text.strip()) < MIN_TEXT_CHARS and images_on_page >= 0


def extract_with_ocr_fallback(
    path: str | Path,
    page_texts: list[PageText],
    *,
    lang: str = DEFAULT_LANG,
) -> tuple[list[PageText], OcrOutcome]:
    """Replace text-poor pages with OCR output; returns updated pages + mode."""

    if not tesseract_available():
        raise OcrUnavailableError(
            "tesseract is not installed; cannot OCR image-only pages"
        )

    outcome = OcrOutcome(lang=lang)
    document = pymupdf.open(str(path))
    try:
        for index, page_text in enumerate(page_texts):
            if index >= len(document):
                break
            doc_page = document[index]
            image_count = len(doc_page.get_images(full=True))
            if page_needs_ocr(page_text, image_count):
                raster = render_page(doc_page)
                text = ocr_page(raster, lang=lang)
                logger.info(
                    "OCR page %d (%d -> %d chars)", page_text.number,
                    len(page_text.text), len(text),
                )
                page_text.text = text
                outcome.pages_ocrd.append(page_text.number)
    finally:
        document.close()

    if outcome.pages_ocrd:
        outcome.mode = "ocr" if len(outcome.pages_ocrd) == len(page_texts) else "hybrid"
    return page_texts, outcome
