"""Speaker-turn segmentation for conference-call transcripts.

Indian concall transcripts use several conventions:
    "Salil Parekh:"                     -> name colon
    "Rohit Rathod - Analyst:"           -> name, role colon
    "Srinath Rao (Head - IR):"          -> name (role) colon
    "Ninad Deshpande, Head - IR:"       -> name, designation colon
This module normalises them into ordered turns with page references.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from .pdf_text import PageText

# Name pattern: starts uppercase; letters/spaces/dots/apostrophes/hyphens;
# 1-6 name tokens; then optional role separated by -, –, or ().
_NAME_PART = r"[^\W\d_](?:[\w'’.\-]*[^\W\d_])?"
_SPEAKER_RE = re.compile(
    rf"^\s*({_NAME_PART}(?:[ .,]{{1,2}}{_NAME_PART}){{0,5}})"  # name
    rf"(?:\s*[—–-]\s*({_NAME_PART}(?:[ -/][\w'’&.\-,(){{}}]*)*)?"  # dash role
    rf"|\s*\(([^)]{{1,80}})\))?"  # parenthesised role
    rf"\s*,?\s*([^:]{{0,80}})?"  # comma role
    rf":\s?(.*)$",
    re.DOTALL,
)
_ANALYST_RE = re.compile(r"analyst|research|equity|fund|investment", re.IGNORECASE)
_OPERATOR_RE = re.compile(r"^operator$|^moderator$", re.IGNORECASE)
_MANAGEMENT_RE = re.compile(
    r"managing\s+director|chief\s+\w+\s+officer|cfo|ceo|coo|cto|chairman|president|"
    r"executive\s+director|whole[- ]time\s+director|cfo|head\b|vice\s+president|"
    r"global\s+head|president\s+&|group\s+ceo|deputy\s+cfo|finance\s+controller|"
    r"investor\s+relations",
    re.IGNORECASE,
)


class SpeakerKind(StrEnum):
    MANAGEMENT = "management"
    ANALYST = "analyst"
    MODERATOR = "moderator"
    UNKNOWN = "unknown"


@dataclass
class Turn:
    speaker: str
    role: str | None
    text: str
    page_start: int
    page_end: int
    kind: SpeakerKind = SpeakerKind.UNKNOWN

    @property
    def word_count(self) -> int:
        return len(self.text.split())


@dataclass
class SegmentResult:
    turns: list[Turn] = field(default_factory=list)
    unmatched_lines: list[str] = field(default_factory=list)

    @property
    def speaker_count(self) -> int:
        return len({turn.speaker for turn in self.turns})


def _classify(speaker: str, role: str | None) -> SpeakerKind:
    combined = f"{speaker} {role or ''}"
    if _OPERATOR_RE.match(speaker.strip()):
        return SpeakerKind.MODERATOR
    if _ANALYST_RE.search(combined):
        return SpeakerKind.ANALYST
    if _MANAGEMENT_RE.search(combined):
        return SpeakerKind.MANAGEMENT
    return SpeakerKind.UNKNOWN


_NAME_TOKEN_RE = re.compile(r"^[A-Z][\w'’&.\-]*$|^[A-Z]{2,}$")


def _looks_like_name(name: str) -> bool:
    """Person/role labels: every token capitalised (e.g. 'Rahul Bharti',
    'MR. KAILASH C. JHANWAR', 'MSIL CFO'). Sentence fragments fail this."""

    tokens = [token for token in re.split(r"\s+", name.strip()) if token]
    if not tokens or len(tokens) > 6:
        return False
    return all(_NAME_TOKEN_RE.match(token) for token in tokens)


def _match_speaker_line(line: str) -> tuple[str, str | None, str] | None:
    match = _SPEAKER_RE.match(line)
    if not match:
        return None
    name = match.group(1).strip()
    role = (match.group(2) or match.group(3) or match.group(4) or "").strip() or None
    body = (match.group(5) or "").strip()
    if not name:
        return None
    # the speaker label may sit on its own line with the speech starting below
    if not _looks_like_name(name):
        return None
    # Reject section headers that happen to end in a colon
    header_blacklist = re.compile(
        r"question|answer|guidance|outlook|key\b|risk|summary|agenda|contents|"
        r"q\s*&\s*a|management\s+remarks|opening\s+remarks",
        re.IGNORECASE,
    )
    if header_blacklist.search(name) and not role:
        return None
    if len(name) > 60:
        return None
    return name, role, body


def segment_pages(page_texts: list[PageText]) -> SegmentResult:
    """Build ordered speaker turns from cleaned page texts."""

    result = SegmentResult()
    current: Turn | None = None

    def flush() -> None:
        nonlocal current
        if current is not None:
            current.text = current.text.strip()
            if current.text:
                current.kind = _classify(current.speaker, current.role)
                result.turns.append(current)
            current = None

    for page in page_texts:
        for line in page.text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            parsed = _match_speaker_line(stripped)
            if parsed:
                flush()
                name, role, body = parsed
                current = Turn(
                    speaker=name,
                    role=role,
                    text=body,
                    page_start=page.number,
                    page_end=page.number,
                )
            elif current is None:
                result.unmatched_lines.append(stripped)
            else:
                current.text += "\n" + stripped
                current.page_end = max(current.page_end, page.number)
    flush()
    return result
