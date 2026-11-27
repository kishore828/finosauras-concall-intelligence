"""Rules that decide whether an announcement is an earnings-call transcript.

Both exchanges file many unrelated announcements; classification must be
conservative (false positives cost a download, false negatives cost coverage).
Matched against real NSE and BSE corporate announcement payloads:
- NSE frequently sets ``desc = "Analysts/Institutional Investor Meet/Con. Call Updates"``
  with ``attchmntText = "<Company> has informed the Exchange about Transcript"``.
- BSE frequently sets ``SUBCATNAME = "Earnings Call Transcript"`` or ``General`` with
  ``NEWSSUB = "Transcript Of Earnings Call"``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .metadata import parse_quarter_label

# Strong transcript markers.
_TRANSCRIPT_RE = re.compile(
    r"earnings\s+call\s+transcript|call\s+transcript|transcript\s+of\s+(the\s+)?"
    r"(earnings|concall|con\.?\s*call|conference\s+call|analyst|investor|quarterly\s+results)|"
    r"transcripts?\s+of\s+(the\s+)?(?:earnings|call)|concall\s+transcript|"
    r"earnings\s+conference\s+call\s+transcript|"
    r"informed\s+the\s+exchange\s+(?:about|regarding)\s+['\"]?transcript\b",
    re.IGNORECASE,
)
# Subcategory strings used by BSE ("Earnings Call Transcript" / "Announcement under Regulation 30 (LODR)-Earnings Call Transcript").
_TRANSCRIPT_SUBCATEGORY_RE = re.compile(r"earnings\s+call\s+transcript", re.IGNORECASE)

# Weaker markers that still indicate an event transcript when combined with a
# transcript word elsewhere in the text.
_CALL_RE = re.compile(
    r"earnings\s+call|conference\s+call|con\.?\s*call|analyst\s+(call|meet|meeting|interaction)|"
    r"analysts\s*/\s*institutional\s+investor\s+meet|investor\s+(call|meet|meeting)|"
    r"post\s+results\s+call",
    re.IGNORECASE,
)

_AUDIO_RE = re.compile(
    r"audio\s+recording|audio\s+file|audio[- ]video\s+recording|link\s+of\s+(?:audio|video|recording)|"
    r"recording\s+of\s+(?:the\s+)?(?:earnings|conference|analyst|call)|"
    r"call\s+recording|webcast|podcast|mp3|\.mp3\b",
    re.IGNORECASE,
)

_INTIMATION_RE = re.compile(
    r"intimation\s+of\s+(?:schedule|earning|concall|analyst|investor)|schedule\s+of\s+|"
    r"notice\s+of\s+(?:the\s+)?(?:earnings|analyst|conference)|"
    r"(?:earnings|analyst|investor|conference)\s+call\s+(?:intimation|schedule)|"
    r"meeting\s+of\s+analysts|participation\s+in\s+investor\s+meet|"
    r"analyst\s*/\s*investor\s+meet\s*-\s*intimation",
    re.IGNORECASE,
)

_NEGATIVE_RE = re.compile(
    r"newspaper\s+publication|loss\s+of\s+certificate|duplicate\s+share|"
    r"agm\s+notice|poster|newspaper\s+advertisement|credit\s+rating|"
    r"allotment\s+of\s+esop|investor\s+presentation|earnings\s+presentation|"
    r"analyst.{0,30}(presentation|institutional\s+investor\s+meet(ing)?\s+intimation)",
    re.IGNORECASE,
)


@dataclass
class Classification:
    is_transcript: bool
    is_audio_only: bool = False
    is_call_intimation: bool = False
    quarter_hint: str | None = None
    matched_terms: list[str] = field(default_factory=list)

    @property
    def actionable(self) -> bool:
        """True when the announcement should enter the processing pipeline."""

        return self.is_transcript or self.is_audio_only


def classify_announcement(
    headline: str,
    description: str | None = None,
    subcategory: str | None = None,
) -> Classification:
    text = " ".join(part for part in (headline, description, subcategory) if part)
    matched: list[str] = []

    quarter_hint = parse_quarter_label(text)

    is_transcript = False
    if _TRANSCRIPT_RE.search(text) or (
        subcategory and _TRANSCRIPT_SUBCATEGORY_RE.search(subcategory)
    ):
        is_transcript = True
        matched.append("transcript")
    elif _CALL_RE.search(text) and re.search(r"\btranscripts?\b", text, re.IGNORECASE):
        is_transcript = True
        matched.append("call+transcript")

    is_audio_only = bool(_AUDIO_RE.search(text)) and not is_transcript
    if is_audio_only:
        matched.append("audio")

    is_intimation = bool(_INTIMATION_RE.search(text)) and not is_transcript and not is_audio_only
    if is_intimation:
        matched.append("intimation")

    if _NEGATIVE_RE.search(text) and not is_transcript and not is_audio_only:
        matched.append("negative")
        return Classification(
            is_transcript=False,
            is_audio_only=False,
            is_call_intimation=False,
            quarter_hint=quarter_hint,
            matched_terms=matched,
        )

    return Classification(
        is_transcript=is_transcript,
        is_audio_only=is_audio_only,
        is_call_intimation=is_intimation,
        quarter_hint=quarter_hint,
        matched_terms=matched,
    )
