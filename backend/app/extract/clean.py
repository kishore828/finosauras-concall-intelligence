"""Text cleaning: repeated headers/footers, page numbers, whitespace noise."""

from __future__ import annotations

import re

_PAGE_NUMBER_RE = re.compile(
    r"^\s*(page\s*\d+\s*(of|/|\|)\s*\d+|\d{1,3}\s*\|\s*\w|\d{1,3}\s*$|"
    r"page\s*\d+|www\.[\w.-]+|www\.[\w.-]+/[\w/.-]*)\s*$",
    re.IGNORECASE,
)
_SEPARATOR_RE = re.compile(r"^[\s_\-–—=*.•~|]{4,}$")


def _normalize_for_comparison(line: str) -> str:
    """Normalize digits so 'Page 3 of 20' and 'Page 4 of 20' collapse together."""

    lowered = line.strip().lower()
    digits = re.sub(r"\d+", "#", lowered)
    return re.sub(r"\s+", " ", digits)


def _line_is_noise(line: str) -> bool:
    if not line.strip():
        return True
    if _SEPARATOR_RE.match(line):
        return True
    if _PAGE_NUMBER_RE.match(line):
        return True
    stripped = line.strip()
    if len(stripped) <= 3 and not stripped.replace(".", "").replace("#", "").isdigit():
        return True
    return False


def repeated_lines(page_texts: list[str], *, threshold: float = 0.34) -> set[str]:
    """Lines that appear on a large share of pages (headers/footers/disclaimers)."""

    if len(page_texts) < 3:
        return set()
    counts: dict[str, int] = {}
    for text in page_texts:
        seen: set[str] = set()
        for line in text.splitlines():
            key = _normalize_for_comparison(line)
            if len(key) >= 4 and key not in seen:
                seen.add(key)
                counts[key] = counts.get(key, 0) + 1
    minimum = max(2, int(len(page_texts) * threshold))
    return {key for key, count in counts.items() if count >= minimum}


def clean_page_text(text: str, *, drop_lines: set[str] | None = None) -> str:
    kept: list[str] = []
    for line in text.splitlines():
        key = _normalize_for_comparison(line)
        if drop_lines and len(key) >= 4 and key in drop_lines:
            continue
        if _line_is_noise(line):
            continue
        kept.append(line.rstrip())
    return "\n".join(kept).strip()


def clean_pages(page_texts: list[str]) -> list[str]:
    """Remove repeated headers/footers and page numbers across all pages."""

    drop = repeated_lines(page_texts)
    return [clean_page_text(text, drop_lines=drop) for text in page_texts]


def clean_text(raw: str) -> str:
    """Global whitespace normalisation (no line merging)."""

    text = raw.replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
