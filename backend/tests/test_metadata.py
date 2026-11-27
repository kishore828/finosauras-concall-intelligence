"""Quarter and call-date inference."""

import datetime as dt

import pytest

from app.ingest.metadata import (
    parse_call_date,
    parse_quarter_label,
    parse_date,
    quarter_from_period_end,
)


def test_quarter_from_period_end():
    assert quarter_from_period_end(dt.date(2026, 9, 30)) == "Q2 FY27"
    assert quarter_from_period_end(dt.date(2026, 6, 30)) == "Q1 FY27"
    assert quarter_from_period_end(dt.date(2026, 12, 31)) == "Q3 FY27"
    assert quarter_from_period_end(dt.date(2027, 3, 31)) == "Q4 FY27"
    with pytest.raises(ValueError):
        quarter_from_period_end(dt.date(2026, 8, 15))


def test_explicit_fy_labels():
    assert parse_quarter_label("Earnings call transcript Q2 FY27") == "Q2 FY27"
    assert parse_quarter_label("Transcript Q2FY27") == "Q2 FY27"
    assert parse_quarter_label("results for Q3 FY 2027") == "Q3 FY27"
    assert parse_quarter_label("Q1 FY26 call") == "Q1 FY26"


def test_quarter_from_period_end_dates():
    text = (
        "Transcript of the earnings call held on 23rd October, 2026 for the "
        "quarter ended 30th September, 2026"
    )
    assert parse_quarter_label(text) == "Q2 FY27"
    assert parse_quarter_label("quarter ended September 2026") == "Q2 FY27"
    assert parse_quarter_label("Quarter Ended 30.09.2026") == "Q2 FY27"


def test_quarter_none_for_noise():
    assert parse_quarter_label("Board meeting intimation") is None


def test_parse_call_date_prefers_held_on():
    text = "Announcement dated November 5, 2026 transcript of call held on October 23, 2026"
    assert parse_call_date(text) == dt.date(2026, 10, 23)


def test_parse_call_date_fallback():
    assert parse_call_date("Sun Pharma Q2 FY27 | 06:30 pm October 30, 2026") == dt.date(
        2026, 10, 30
    )
    assert parse_call_date("no dates in here") is None


def test_parse_date_formats():
    assert parse_date("30th September, 2026") == dt.date(2026, 9, 30)
    assert parse_date("September 30, 2026") == dt.date(2026, 9, 30)
    assert parse_date("2026-10-30") == dt.date(2026, 10, 30)
    assert parse_date("30-09-2026") == dt.date(2026, 9, 30)
