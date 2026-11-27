"""Full pipeline end-to-end: synthetic transcript -> extracted -> summarized.

Uses the real extraction/chunking/grounding code with a scripted LLM provider
(monkeypatched into the runner), exercising the genuine state machine.
"""

import json

import pytest
from sqlalchemy import select

from app.db.models import Filing, FilingState, Summary, Transcript
from app.ingest.service import ingest_local_file
from tests.pdf_helpers import make_transcript_pdf

PIPELINE_TEXT = (
    "Chairman: Good afternoon. The company delivered revenue of INR 1,450 crore, "
    "up 11.8% vis-a-vis Q2 FY26, with EBITDA margin at 29.3%. Domestic volume "
    "grew 9% year on year.\n\n"
    "CFO: We expect strong demand in H2 FY27 and continue to invest in capacity. "
    "Capital expenditure plans for FY27 remain around INR 900 crore.\n\n"
    "Analyst (Rohit Rao, Prime Securities): What drove the margin improvement?\n"
    "CFO: Product mix improvements and operating leverage drove the margins.\n\n"
    "Moderator: That concludes the Q&A. Thank you all for joining the call."
)


@pytest.fixture()
def patched_provider(monkeypatch, fake_provider):
    monkeypatch.setattr("app.pipeline.runner.build_provider", lambda settings: fake_provider)
    return fake_provider


async def test_full_pipeline_summarizes(session_factory, settings, patched_provider):
    pdf = make_transcript_pdf(
        settings.documents_dir / "e2e.pdf", speakers=["Chairman", "CFO", "Analyst", "Moderator"]
    )
    filing = await ingest_local_file(
        session_factory, settings, file_path=str(pdf),
        company_name="Wipro Limited", nse_symbol="WIPRO", bse_code="507685",
        quarter="Q2 FY27", call_date="2026-10-15",
        source_url="https://ir.example.com/transcript.pdf",
    )

    from app.pipeline.runner import process_filing

    final_state = await process_filing(
        filing.id, session_factory=session_factory, settings=settings
    )
    assert final_state == FilingState.SUMMARIZED.value

    async with session_factory() as session:
        row = await session.get(Filing, filing.id)
        assert row.state == FilingState.SUMMARIZED
        assert row.completed_at is not None
        assert row.transcript is not None
        assert row.transcript.word_count > 50
        assert row.transcript.n_pages == 3

        summary = (
            await session.execute(
                select(Summary).where(Summary.filing_id == filing.id, Summary.is_latest)
            )
        ).scalars().first()
        assert summary is not None
        payload = summary.payload
        assert payload["company"] == "Wipro Limited"
        assert payload["quarter"] == "Q2 FY27"
        assert payload["call_date"] == "2026-10-15"
        assert len(payload["tldr"]) >= 1
        # fabricated metric from the fake provider must be dropped by grounding
        metric_names = {metric["metric"] for metric in payload["key_metrics"]}
        assert "Fabricated metric" not in metric_names
        assert "Revenue" in metric_names
        # grounded metric value must match the transcript text
        revenue = next(m for m in payload["key_metrics"] if m["metric"] == "Revenue")
        assert revenue["value"] == "INR 1,450 crore"
        assert payload["management_sentiment"]["overall"] in {"positive", "neutral", "cautious", "negative"}
        assert summary.markdown.startswith("# Wipro Limited")
        assert summary.grounding["verdict"] in {"pass", "warning"}


async def test_pipeline_is_idempotent_on_terminal(session_factory, settings, patched_provider):
    pdf = make_transcript_pdf(settings.documents_dir / "e2e2.pdf")
    filing = await ingest_local_file(
        session_factory, settings, file_path=str(pdf),
        company_name="Test Motors Limited", nse_symbol="TESTM", quarter="Q2 FY27",
    )
    from app.pipeline.runner import process_filing

    await process_filing(filing.id, session_factory=session_factory, settings=settings)
    again = await process_filing(filing.id, session_factory=session_factory, settings=settings)
    assert again == FilingState.SUMMARIZED.value


async def test_duplicate_content_detection(session_factory, settings, patched_provider):
    pdf = make_transcript_pdf(settings.documents_dir / "dup.pdf")
    first = await ingest_local_file(
        session_factory, settings, file_path=str(pdf),
        company_name="Wipro Limited", nse_symbol="WIPRO", quarter="Q2 FY27",
        source_url="https://nse.example/dup.pdf",
    )
    from app.pipeline.runner import process_filing

    await process_filing(first.id, session_factory=session_factory, settings=settings)

    # same bytes under a different "exchange" announcement -> duplicate
    filing2 = await ingest_local_file(
        session_factory, settings, file_path=str(pdf),
        company_name="Wipro Limited", nse_symbol="WIPRO", quarter="Q3 FY27",
        source_url="https://bse.example/dup.pdf",
    )
    # quarter pre-dedup does not match (different quarter label) but the
    # content-hash check must mark it duplicate at download stage
    from app.pipeline.runner import TerminalState

    try:
        await process_filing(filing2.id, session_factory=session_factory, settings=settings)
        state_seen = False
    except TerminalState as exc:
        state_seen = exc.state_value == FilingState.DUPLICATE.value
    async with session_factory() as session:
        row = await session.get(Filing, filing2.id)
        assert row.state == FilingState.DUPLICATE
        assert row.duplicate_of_filing_id == first.id
    assert state_seen
