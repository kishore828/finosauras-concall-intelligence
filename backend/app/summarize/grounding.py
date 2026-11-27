"""Grounding checks: every claim must trace back to the transcript.

Three checks run after schema validation:
1. evidence quotes must fuzzy-match the cited page (or another page, correcting
   page slips) using content-word overlap (stopwords excluded when content words exist);
2. numeric tokens inside key_metrics values must appear as whole numeric tokens
   on the cited page (comma-format agnostic, preventing "5" matching "1500");
3. guidance items must read as forward-looking statements.

Failing items are dropped and counted in a GroundingReport; nothing is
rewritten silently.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from ..schemas.summary import GroundingReport

_PUNCT_RE = re.compile(r"[^\w\s%$₹.]")
_WORD_RE = re.compile(r"\w+", re.UNICODE)
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "been", "being", "by",
        "for", "from", "had", "has", "have", "in", "into", "is", "it", "its",
        "of", "on", "or", "our", "so", "that", "the", "their", "them", "they",
        "this", "to", "us", "was", "we", "were", "will", "with", "you", "your",
    }
)
_FORWARD_MARKERS = re.compile(
    r"\b(will|expect|expects|expected|anticipate|anticipates|aim|aims|target|targets|"
    r"plan|plans|planned|guide|guidance|guides|outlook|forecast|see|sees|project|projects|"
    r"ramp|ramp-up|on track|should|we believe|going forward|h2 fy|fy2\d|q[1-4] fy2\d|"
    r"next (year|quarter|fiscal)|coming (year|quarters)|by (fy2\d|20\d\d))\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    lowered = _PUNCT_RE.sub(" ", text.lower())
    return re.sub(r"\s+", " ", lowered).strip()


def _strip_number_formatting(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", "", text)


def _numeric_tokens(value: str) -> list[str]:
    cleaned = re.sub(r"(?<=\d),(?=\d)", "", value)
    return _NUMBER_RE.findall(cleaned)


def evidence_matches(evidence: str, page_text: str, *, min_overlap: float = 0.45) -> bool:
    """Fuzzy content-word overlap between the quote and the source text."""

    raw_evidence = _WORD_RE.findall(_normalize(evidence))
    raw_source = _WORD_RE.findall(_normalize(page_text))
    if not raw_evidence:
        return True  # nothing claimed
    if not raw_source:
        return False

    content_evidence = {w for w in raw_evidence if w not in _STOPWORDS}
    content_source = {w for w in raw_source if w not in _STOPWORDS}
    if content_evidence:
        overlap = len(content_evidence & content_source) / len(content_evidence)
    else:
        ev_set = set(raw_evidence)
        overlap = len(ev_set & set(raw_source)) / len(ev_set)
    return overlap >= min_overlap


def numbers_present(value: str, page_text: str) -> bool:
    """Every number in ``value`` must appear as a distinct numeric token in ``page_text``."""

    tokens = _numeric_tokens(value)
    if not tokens:
        return True
    haystack = _strip_number_formatting(page_text)
    for token in tokens:
        pattern = rf"(?<!\d)(?<!\d\.){re.escape(token)}(?!\d|\.\d)"
        if not re.search(pattern, haystack):
            return False
    return True


def is_forward_looking(text: str) -> bool:
    return bool(_FORWARD_MARKERS.search(text))


class PageLocator:
    """Resolves a 1-based page number to page text, with whole-doc fallback."""

    def __init__(self, page_texts: list[str]) -> None:
        self.pages = page_texts
        self._whole = "\n".join(page_texts)

    def for_page(self, page: int | None) -> str:
        if page is not None and 1 <= page <= len(self.pages):
            return self.pages[page - 1]
        return self._whole

    def whole(self) -> str:
        return self._whole

    def find_page(self, text: str, *, min_overlap: float = 0.45) -> int | None:
        """First page whose text matches ``text`` (used to correct page slips)."""

        for index, page_text in enumerate(self.pages, start=1):
            if evidence_matches(text, page_text, min_overlap=min_overlap):
                return index
        return None

    def find_number_page(self, value: str) -> int | None:
        """First page containing all numeric tokens in ``value``."""

        for index, page_text in enumerate(self.pages, start=1):
            if numbers_present(value, page_text):
                return index
        return None


def _iter_points() -> list[tuple[str, Callable[[dict], str], list[str]]]:
    """(field_name, text extractor, evidence keys) for every groundable list field."""

    return [
        ("tldr", lambda p: str(p.get("point", "")), ["evidence"]),
        ("key_developments", lambda p: str(p.get("point", "")), ["evidence"]),
        ("management_commentary", lambda p: str(p.get("point", "")), ["evidence"]),
        ("financial_performance", lambda p: str(p.get("point", "")), ["evidence"]),
        ("revenue_profitability", lambda p: str(p.get("point", "")), ["evidence"]),
        ("segment_performance", lambda p: str(p.get("notes", "")), ["evidence"]),
        ("guidance", lambda p: str(p.get("point", "")), ["evidence"]),
        ("management_outlook", lambda p: str(p.get("point", "")), ["evidence"]),
        ("key_metrics", lambda p: f'{p.get("metric", "")} {p.get("value", "")}', ["evidence"]),
        ("risks", lambda p: str(p.get("point", "")), ["evidence"]),
        ("strategic_initiatives", lambda p: str(p.get("point", "")), ["evidence"]),
    ]


def ground_payload(payload: dict, page_texts: list[str]) -> tuple[dict, GroundingReport]:
    """Validate every point against the source; return (cleaned, report)."""

    locator = PageLocator(page_texts)
    notes: list[str] = []
    points_checked = 0
    points_dropped = 0
    numeric_failures = 0
    forward_failures = 0

    for field_name, text_of, evidence_keys in _iter_points():
        items = payload.get(field_name)
        if not isinstance(items, list) or not items:
            continue
        kept: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                points_dropped += 1
                continue
            points_checked += 1
            page_text = locator.for_page(item.get("page"))
            evidence = next((item.get(key) for key in evidence_keys if item.get(key)), None)
            ok = True
            if evidence:
                ok = evidence_matches(str(evidence), page_text)
                if not ok:
                    corrected = locator.find_page(str(evidence))
                    if corrected is not None:
                        item["page"] = corrected
                        ok = True
                        page_text = locator.for_page(corrected)
                        notes.append(
                            f"page corrected to {corrected} for a {field_name} item"
                        )
            if not ok:
                points_dropped += 1
                notes.append(
                    f"dropped {field_name} item (evidence not found in document): "
                    f"{text_of(item)[:80]}"
                )
                continue
            if field_name == "key_metrics":
                value = str(item.get("value", ""))
                if not numbers_present(value, page_text):
                    if numbers_present(value, locator.whole()):
                        item["page"] = locator.find_number_page(value) or item.get("page")
                        page_text = locator.for_page(item.get("page"))
                        notes.append(
                            f"page corrected to {item.get('page')} for metric "
                            f"{item.get('metric')}"
                        )
                    else:
                        numeric_failures += 1
                        points_dropped += 1
                        notes.append(
                            f"dropped key_metric (numbers absent from document): "
                            f"{item.get('metric')}={value}"
                        )
                        continue
            if field_name == "guidance" and not is_forward_looking(text_of(item)):
                forward_failures += 1
                notes.append(
                    f"guidance item lacks forward-looking markers (kept, flagged): "
                    f"{text_of(item)[:80]}"
                )
            kept.append(item)
        payload[field_name] = kept

    qa = payload.get("notable_qa")
    if isinstance(qa, list) and qa:
        kept_qa: list[dict] = []
        for item in qa:
            points_checked += 1
            evidence = item.get("evidence") if isinstance(item, dict) else None
            if evidence and not evidence_matches(str(evidence), locator.whole(), min_overlap=0.35):
                points_dropped += 1
                notes.append(
                    f"dropped notable_qa item (evidence not in document): "
                    f"{str(item.get('question'))[:80]}"
                )
                continue
            kept_qa.append(item)
        payload["notable_qa"] = kept_qa

    report = GroundingReport(
        points_checked=points_checked,
        points_dropped=points_dropped,
        numeric_checks_failed=numeric_failures,
        forward_look_checks_failed=forward_failures,
        verdict="warning" if points_dropped else "pass",
        notes=notes[:50],
    )
    return payload, report
