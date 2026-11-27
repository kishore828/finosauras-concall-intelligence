"""Post-download verification that a PDF really is an earnings-call transcript.

Exchanges sometimes file invitations or press releases under transcript-like
headings; verification uses document content, not just the headline.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .pdf_text import PageText
from .speakers import segment_pages

_KEYWORDS = {
    "earnings call": 2,
    "conference call": 2,
    "transcript": 3,
    "analyst": 1,
    "q&a": 1,
    "question and answer": 1,
    "operator": 1,
    "management": 1,
    "management discussion": 2,
    "investor call": 2,
    "analyst meet": 2,
    "earnings conference call": 3,
}


@dataclass
class VerifyResult:
    ok: bool
    reason: str
    signals: dict = field(default_factory=dict)


def verify_transcript(page_texts: list[PageText]) -> VerifyResult:
    if not page_texts:
        return VerifyResult(False, "document has no extractable pages", {})

    sample = "\n".join(page.text for page in page_texts[:6]).lower()
    keyword_hits = sum(1 for keyword in _KEYWORDS if keyword in sample)
    explicit = sum(
        weight
        for keyword, weight in _KEYWORDS.items()
        if keyword in sample and keyword in {"transcript", "earnings call", "conference call", "earnings conference call"}
    )

    turns = segment_pages(page_texts)
    speakers = turns.speaker_count
    has_operator = any(turn.kind.value == "moderator" for turn in turns.turns)
    has_qa = bool(re.search(r"q\s*&\s*a|question\s+and\s+answer", sample))

    signals = {
        "keyword_hits": keyword_hits,
        "explicit_hits": explicit,
        "speaker_count": speakers,
        "turn_count": len(turns.turns),
        "has_operator": has_operator,
        "has_qa": has_qa,
    }

    if explicit >= 2 and speakers >= 2:
        return VerifyResult(True, "explicit transcript markers and multiple speakers", signals)
    if speakers >= 5 and (keyword_hits >= 2 or has_operator):
        return VerifyResult(True, "multi-speaker call with call vocabulary", signals)
    if has_qa and speakers >= 3:
        return VerifyResult(True, "Q&A section with multiple speakers", signals)
    if keyword_hits >= 3 and speakers >= 2:
        return VerifyResult(True, "strong transcript vocabulary", signals)
    return VerifyResult(
        False,
        "document does not look like an earnings-call transcript "
        f"(keywords={keyword_hits}, speakers={speakers})",
        signals,
    )
