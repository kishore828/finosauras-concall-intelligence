"""Summary schema, grounding, merge, markdown, sentiment."""

import pytest
from pydantic import ValidationError

from app.schemas.summary import SummaryPayload
from app.summarize.grounding import (
    evidence_matches,
    ground_payload,
    is_forward_looking,
    numbers_present,
)
from app.summarize.markdown import render_markdown
from app.summarize.merge import merge_chunk_outputs
from app.summarize.sentiment import lexicon_tone

PAGES = [
    "The company reported revenue of INR 1,450 crore, up 11.8% vis-a-vis Q2 FY26. Domestic volume grew 9%.",
    "CFO: we expect strong demand in H2 FY27 and continued margin tailwinds going forward.",
    "Analyst asked about costs; management answered: product mix improvements drove margins.",
]

BASE = {
    "company": "Test Ltd",
    "quarter": "Q2 FY27",
    "source": "manual",
    "tldr": [{"point": "Revenue grew strongly", "evidence": "up 11.8% vis-a-vis Q2 FY26", "page": 1}],
    "management_sentiment": {"overall": "positive", "confidence": 0.6, "rationale": "ok"},
}


def test_schema_accepts_valid_payload():
    payload = SummaryPayload.model_validate(BASE)
    assert payload.schema_version == "1.1"
    assert payload.scrip_code is None


def test_schema_rejects_unknown_fields():
    with pytest.raises(ValidationError, match="surprise"):
        SummaryPayload.model_validate({**BASE, "surprise_field": 1})


def test_schema_rejects_bad_sentiment():
    with pytest.raises(ValidationError):
        SummaryPayload.model_validate(
            {**BASE, "management_sentiment": {"overall": "excited", "confidence": 2, "rationale": "x"}}
        )


def test_evidence_matching():
    assert evidence_matches("up 11.8% vis-a-vis Q2 FY26", PAGES[0])
    assert not evidence_matches("totally unrelated moonshot claim", PAGES[0])


def test_numbers_present_format_agnostic():
    assert numbers_present("INR 1,450 crore", PAGES[0])
    assert numbers_present("1450", PAGES[0])
    assert not numbers_present("INR 9,999 crore", PAGES[0])


def test_forward_looking_markers():
    assert is_forward_looking("We expect strong demand in H2 FY27")
    assert not is_forward_looking("Revenue was INR 1,450 crore in the quarter")


def test_grounding_drops_fabricated_metric():
    payload = {
        "key_metrics": [
            {"metric": "Revenue", "value": "INR 1,450 crore", "page": 1},
            {"metric": "Fabricated", "value": "INR 9,999 crore", "page": 1},
        ],
        "notable_qa": [],
    }
    cleaned, report = ground_payload(payload, PAGES)
    assert len(cleaned["key_metrics"]) == 1
    assert report.numeric_checks_failed == 1
    assert report.verdict == "warning"


def test_grounding_corrects_page_slip():
    payload = {
        "tldr": [
            {"point": "Strong H2 demand expected", "evidence": "we expect strong demand in H2 FY27", "page": 1}
        ]
    }
    cleaned, report = ground_payload(payload, PAGES)
    assert cleaned["tldr"][0]["page"] == 2  # corrected from 1
    assert report.points_dropped == 0


def test_grounding_drops_unfindable_evidence():
    payload = {"risks": [{"point": "Alien invasion risk", "evidence": "aliens invaded the market", "page": 1}]}
    cleaned, report = ground_payload(payload, PAGES)
    assert cleaned["risks"] == []
    assert report.points_dropped == 1


def test_merge_dedupes_similar_points():
    outputs = [
        {
            "financial_performance": [
                {"point": "Revenue grew 11.8% YoY to INR 1,450 crore", "page": 1, "evidence": "a"},
            ]
        },
        {
            "financial_performance": [
                {"point": "Revenue grew 11.8% YoY to INR 1,450 crore", "page": 2, "evidence": "b", "context": "x"},
            ]
        },
    ]
    merged = merge_chunk_outputs(outputs)
    assert len(merged["financial_performance"]) == 1
    assert merged["financial_performance"][0]["context"] == "x" or merged["financial_performance"][0]["page"]


def test_merge_drops_non_dicts():
    merged = merge_chunk_outputs([{"risks": ["not a dict", {"point": "ok"}]}])
    assert merged["risks"] == [{"point": "ok"}]


def test_lexicon_tone():
    assert lexicon_tone("We delivered strong growth; margins improved.")[1] == "positive"
    assert lexicon_tone("Demand was weak; margins under pressure.")[1] == "negative"
    assert lexicon_tone("In line with our expectations.")[1] == "neutral"


def test_markdown_renders_all_sections():
    payload = SummaryPayload.model_validate(
        {
            **BASE,
            "key_metrics": [{"metric": "Revenue", "value": "INR 1,450 crore", "change_yoy": "11.8%"}],
            "segment_performance": [{"segment": "Domestic", "notes": "grew 9%"}],
            "guidance": [{"point": "Strong H2 FY27 demand", "timeline": "H2 FY27", "area": "demand"}],
            "notable_qa": [{"question": "Margins?", "answer": "Mix improvements", "asked_by": "R. Rao"}],
            "risks": [{"point": "Cost pressure"}],
            "missing_fields": ["segment_performance"],
            "grounding": {"verdict": "pass", "points_checked": 3, "points_dropped": 0,
                          "numeric_checks_failed": 0, "forward_look_checks_failed": 0, "notes": []},
        }
    )
    markdown = render_markdown(payload.model_dump())
    assert markdown.startswith("# Test Ltd")
    assert "| Metric | Value |" in markdown
    assert "| Segment | Notes |" in markdown
    assert "Strong H2 FY27 demand" in markdown
    assert "Q — R. Rao" in markdown
    assert "Information Gaps" in markdown
    assert "grounding: pass" in markdown
