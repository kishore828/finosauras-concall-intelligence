"""Chunking: speaker-turn-aware, page-referenced chunks for the map stage."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .pdf_text import PageText
from .speakers import SegmentResult, Turn

DEFAULT_MAX_CHARS = 5200


@dataclass
class Chunk:
    index: int
    text: str
    pages: list[int]
    speakers: list[str] = field(default_factory=list)
    section: str = "body"  # "opening" | "body" | "qa"


def _split_long_text(text: str, max_chars: int) -> list[str]:
    """Split a turn that exceeds the budget at paragraph boundaries."""

    if len(text) <= max_chars:
        return [text]
    parts: list[str] = []
    buffer = ""
    for paragraph in re.split(r"\n\s*\n", text):
        if len(paragraph) > max_chars:
            if buffer:
                parts.append(buffer)
                buffer = ""
            parts.extend(paragraph[i : i + max_chars] for i in range(0, len(paragraph), max_chars))
            continue
        if len(buffer) + len(paragraph) + 2 > max_chars:
            parts.append(buffer)
            buffer = paragraph
        else:
            buffer = f"{buffer}\n\n{paragraph}" if buffer else paragraph
    if buffer:
        parts.append(buffer)
    return [part for part in parts if part.strip()]


def _turn_header(turn: Turn) -> str:
    role = f" ({turn.role})" if turn.role else ""
    return f"{turn.speaker}{role}:"


def _turn_block(turn: Turn) -> str:
    """Turn text with an explicit page marker for evidence references."""

    return f"[[page {turn.page_start}]]\n{_turn_header(turn)}\n{turn.text}"


@dataclass
class _Pack:
    parts: list[str] = field(default_factory=list)
    chars: int = 0
    turn_ids: list[int] = field(default_factory=list)
    speakers: list[str] = field(default_factory=list)


def chunk_turns(turns: list[Turn], *, max_chars: int = DEFAULT_MAX_CHARS) -> list[Chunk]:
    """Pack consecutive speaker turns into bounded, page-referenced chunks."""

    packs: list[_Pack] = []
    current = _Pack()

    for turn_id, turn in enumerate(turns):
        for section in _split_long_text(_turn_block(turn), max_chars):
            if current.chars + len(section) > max_chars and current.parts:
                packs.append(current)
                current = _Pack()
            current.parts.append(section)
            current.chars += len(section) + 2
            if turn_id not in current.turn_ids:
                current.turn_ids.append(turn_id)
            if turn.speaker not in current.speakers:
                current.speakers.append(turn.speaker)
    if current.parts:
        packs.append(current)

    chunks: list[Chunk] = []
    for pack in packs:
        pages: set[int] = set()
        for turn_id in pack.turn_ids:
            turn = turns[turn_id]
            pages.update(range(turn.page_start, turn.page_end + 1))
        chunks.append(
            Chunk(
                index=len(chunks),
                text="\n\n".join(pack.parts).strip(),
                pages=sorted(pages),
                speakers=list(pack.speakers),
            )
        )
    _label_sections(chunks)
    return chunks


def _label_sections(chunks: list[Chunk]) -> None:
    qa_started = False
    for chunk in chunks:
        if re.search(
            r"^\s*(q\s*&\s*a|question\s+and\s+answer)\s*$",
            chunk.text,
            re.MULTILINE | re.IGNORECASE,
        ):
            qa_started = True
        if qa_started:
            chunk.section = "qa"
        elif chunk.index == 0:
            chunk.section = "opening"


def chunk_from_plain_text(
    cleaned_text: str,
    page_texts: list[PageText],
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> list[Chunk]:
    """Fallback chunking when speaker segmentation found nothing usable.

    Page attribution is approximated line-wise from the cleaned page texts.
    """

    lines = cleaned_text.splitlines()
    page_by_line: list[int] = []
    for page in page_texts:
        page_by_line.extend([page.number] * len(page.text.splitlines()))

    chunks: list[Chunk] = []
    buffer: list[str] = []
    buffer_chars = 0
    buffer_pages: set[int] = set()
    for i, line in enumerate(lines):
        page_num = page_by_line[i] if i < len(page_by_line) else None
        if buffer_chars + len(line) > max_chars and buffer:
            chunks.append(
                Chunk(index=len(chunks), text="\n".join(buffer), pages=sorted(buffer_pages))
            )
            buffer, buffer_chars, buffer_pages = [], 0, set()
        buffer.append(line)
        buffer_chars += len(line) + 1
        if page_num:
            buffer_pages.add(page_num)
    if buffer:
        chunks.append(
            Chunk(index=len(chunks), text="\n".join(buffer), pages=sorted(buffer_pages))
        )
    _label_sections(chunks)
    return chunks


def build_chunks(
    segmentation: SegmentResult, cleaned_pages: list[str]
) -> tuple[list[Chunk], bool]:
    """Produce chunks from segmentation; falls back to plain-text chunking."""

    if segmentation.speaker_count >= 2 and segmentation.turns:
        return chunk_turns(segmentation.turns), True
    page_texts = [
        PageText(number=i + 1, text=text, width=0, height=0)
        for i, text in enumerate(cleaned_pages)
    ]
    joined = "\n".join(cleaned_pages)
    return chunk_from_plain_text(joined, page_texts), False
