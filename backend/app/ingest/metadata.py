"""Quarter and call-date inference from announcement text.

Indian fiscal years run April to March, so the year of the FY label is the
calendar year of the March-end: Sep 2026 quarter -> Q2 FY27, Mar 2027 quarter
-> Q4 FY27.

Separates announcement/publication/upload dates from actual earnings-call
dates so a filing uploaded on November 15 for a call held on November 10
preserves 2026-11-10 rather than substituting the announcement timestamp.
"""

from __future__ import annotations

import datetime as dt
import re

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
_QUARTER_BY_END_MONTH = {6: 1, 9: 2, 12: 3, 3: 4}

_DATE_TOKEN = (
    r"(?:"
    r"\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\.?,?\s+\d{4}"
    r"|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"
    r"|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}[./-]\d{1,2}[./-]\d{4}"
    r")"
)

_FY_QUARTER_RE = re.compile(r"\bQ([1-4])\s*[-/. ]?\s*FY\s*[-/. ]?(\d{2}|\d{4})\b", re.IGNORECASE)
_TEXT_DATE_RE = re.compile(
    r"\b(?:(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})"
    r"|([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4}))\b"
)
_NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTH_YEAR_RE = re.compile(
    r"\b([A-Za-z]{3,9})\.?['\s-]?(\d{2}|\d{4})\b", re.IGNORECASE
)
_HELD_ON_RE = re.compile(
    rf"(?:held\s+on|scheduled\s+(?:for|on)|convened\s+on|took\s+place\s+on|"
    rf"(?:earnings|conference|investor|analyst)\s+call\s+(?:dated|on))\D{{0,20}}?"
    rf"({_DATE_TOKEN})",
    re.IGNORECASE,
)
# Publication / upload / filing intimation dates must NOT be mistaken for call dates.
_PUBLICATION_DATE_RE = re.compile(
    rf"(?:announcement|intimation|disclosure|letter|filing|notice|press\s+release|"
    rf"transcript\s+(?:uploaded|submitted|filed|published))\s*"
    rf"(?:dated|on|submitted\s+on|uploaded\s+on|published\s+on)\D{{0,20}}?{_DATE_TOKEN}"
    rf"|(?:uploaded|published|disseminated|filed)\s+on\D{{0,15}}?{_DATE_TOKEN}",
    re.IGNORECASE,
)
_PERIOD_END_RE = re.compile(
    rf"(?:quarter|half\s+year|nine\s+months|year)\s+ended\s+(?:on\s+)?{_DATE_TOKEN}",
    re.IGNORECASE,
)


def quarter_from_period_end(period_end: dt.date) -> str:
    """Map a fiscal-period end date to a canonical ``Q2 FY27`` style label."""

    quarter = _QUARTER_BY_END_MONTH.get(period_end.month)
    if quarter is None:
        raise ValueError(f"not a fiscal quarter end: {period_end}")
    fy_year = period_end.year if period_end.month <= 3 else period_end.year + 1
    return f"Q{quarter} FY{fy_year % 100:02d}"


def _month_from_name(name: str) -> int | None:
    return _MONTHS.get(name.strip().rstrip(".").lower())


def _two_digit_fy(token: str) -> int:
    year = int(token)
    if year >= 2000:
        year %= 100
    return year


def _parse_date_match(match: re.Match[str]) -> dt.date | None:
    day, name_a, year_a, name_b, day_b, year_b = match.groups()
    try:
        if name_a:
            month = _month_from_name(name_a)
            return dt.date(int(year_a), month, int(day)) if month else None
        month = _month_from_name(name_b or "")
        if month is None:
            return None
        return dt.date(int(year_b), month, int(day_b))
    except ValueError:
        return None


def parse_date(text: str) -> dt.date | None:
    """Extract the first plausible date from a piece of text."""

    for match in _TEXT_DATE_RE.finditer(text):
        parsed = _parse_date_match(match)
        if parsed and dt.date(1995, 1, 1) <= parsed <= dt.date.today() + dt.timedelta(days=30):
            return parsed
    iso = _ISO_DATE_RE.search(text)
    if iso:
        try:
            parsed = dt.date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
            if dt.date(1995, 1, 1) <= parsed <= dt.date.today() + dt.timedelta(days=30):
                return parsed
        except ValueError:
            pass
    numeric = _NUMERIC_DATE_RE.search(text)
    if numeric:
        day, month, year = (int(numeric.group(i)) for i in (1, 2, 3))
        try:
            parsed = dt.date(year, month, day)
            if dt.date(1995, 1, 1) <= parsed <= dt.date.today() + dt.timedelta(days=30):
                return parsed
        except ValueError:
            return None
    return None


def _month_year_match(match: re.Match[str]) -> dt.date | None:
    name, year_token = match.groups()
    month = _month_from_name(name)
    if month is None:
        return None
    year = int(year_token)
    if year < 100:
        year += 2000 if year < 70 else 1900
    if not 1995 <= year <= dt.date.today().year + 2:
        return None
    if month not in _QUARTER_BY_END_MONTH:
        return None
    return dt.date(year, month, 1)


def parse_quarter_label(text: str) -> str | None:
    """Infer a canonical quarter label (``Q2 FY27``) from free text."""

    explicit = _FY_QUARTER_RE.search(text)
    if explicit:
        return f"Q{int(explicit.group(1))} FY{_two_digit_fy(explicit.group(2)):02d}"

    for match in _TEXT_DATE_RE.finditer(text):
        parsed = _parse_date_match(match)
        if parsed and parsed.day >= 25 and parsed.month in _QUARTER_BY_END_MONTH:
            return quarter_from_period_end(parsed)

    for numeric in _NUMERIC_DATE_RE.finditer(text):
        day, month, year = (int(numeric.group(i)) for i in (1, 2, 3))
        if year >= 2000 and day >= 25 and month in _QUARTER_BY_END_MONTH:
            return quarter_from_period_end(dt.date(year, month, day))
    iso = _ISO_DATE_RE.search(text)
    if iso:
        try:
            parsed = dt.date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
            if parsed.day >= 25 and parsed.month in _QUARTER_BY_END_MONTH:
                return quarter_from_period_end(parsed)
        except ValueError:
            pass

    if re.search(r"quarter\s+ended|quarter\s+and\s+half\s+year\s+ended|results\s+for", text, re.I):
        for match in _MONTH_YEAR_RE.finditer(text):
            parsed = _month_year_match(match)
            if parsed:
                return quarter_from_period_end(parsed)

    return None


def parse_call_date(text: str, *, fallback_dates: bool = True) -> dt.date | None:
    """Extract the date the earnings call was held (or scheduled) from free text.

    Prefers explicit call-date phrases (``held on ...``). Strips publication,
    upload, and period-end date clauses before fallback so announcement
    publication timestamps are never substituted as the call date.
    """

    held = _HELD_ON_RE.search(text)
    if held:
        parsed = parse_date(held.group(1))
        if parsed:
            return parsed
    if not fallback_dates:
        return None
    cleaned = _PUBLICATION_DATE_RE.sub(" ", text)
    cleaned = _PERIOD_END_RE.sub(" ", cleaned)
    return parse_date(cleaned)
