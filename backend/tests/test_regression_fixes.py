"""Regression tests covering Phase 2-10 engineering fixes."""

from __future__ import annotations

import datetime as dt

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.errors import LLMError
from app.db.models import (
    Company,
    Filing,
    FilingSource,
    FilingState,
    Job,
    JobKind,
    JobStatus,
)
from app.ingest.base import AnnouncementDTO
from app.ingest.classify import classify_announcement
from app.ingest.metadata import parse_call_date
from app.ingest.service import create_filing, ensure_company, ingest_local_file, upsert_announcement
from app.ingest.watchlist import WatchlistCompany
from app.main import create_app
from app.pipeline.events import build_summary_created_event, bus
from app.pipeline.states import clear_queued_events, commit_and_publish, transition
from app.summarize.grounding import evidence_matches, numbers_present
from app.summarize.pipeline import _compact_digest, _sanitize_llm_items
from tests.pdf_helpers import make_transcript_pdf


def test_ws_canonical_route_and_full_summary_event(engine):
    """P0.1 & P0.4: canonical /ws/events accepts connections and receives full summary.created."""

    app = create_app()
    with TestClient(app) as client, client.websocket_connect("/ws/events") as ws:
        welcome = ws.receive_json()
        assert welcome["type"] == "connected"
        assert welcome["schema_version"] == "1.1"

        import asyncio

        event = build_summary_created_event(
            filing_id=42,
            summary_id=7,
            company_id=1,
            company="Wipro Limited",
            nse_symbol="WIPRO",
            bse_code="507685",
            quarter="Q2 FY27",
            source_exchange="NSE",
            source_url="https://nsearchives.nseindia.com/test.pdf",
            summary_payload={"company": "Wipro Limited", "tldr": [{"point": "Revenue up"}]},
        )
        asyncio.run(bus.publish(event))
        received = ws.receive_json()
        assert received["type"] == "summary.created"
        assert received["schema_version"] == "1.1"
        assert received["event_id"]
        assert received["ts"]
        assert received["filing_id"] == 42
        assert received["data"]["summary_id"] == 7
        assert received["data"]["company"]["nse_symbol"] == "WIPRO"
        assert received["data"]["source_exchange"] == "NSE"
        assert received["data"]["summary"]["company"] == "Wipro Limited"


async def test_rollback_does_not_publish_events(session_factory):
    """P0.4: queued state/summary events must not publish if the DB transaction rolls back."""

    queue = bus.subscribe()
    try:
        async with session_factory() as session:
            company = Company(name="Rollback Ltd", slug="rollback-ltd")
            session.add(company)
            await session.flush()
            filing = Filing(
                company_id=company.id,
                source=FilingSource.MANUAL,
                state=FilingState.DISCOVERED,
            )
            session.add(filing)
            await session.flush()
            await transition(session, filing, FilingState.QUEUED, company_name="Rollback Ltd")
            clear_queued_events(session)
            await session.rollback()
        assert queue.empty()
    finally:
        bus.unsubscribe(queue)


async def test_retry_lifecycle_recovers_on_subsequent_attempt(
    session_factory, settings, monkeypatch, fake_provider
):
    """P0.3: transient LLM failure enters RETRY_WAIT (not terminal) and succeeds on retry."""

    pdf = make_transcript_pdf(settings.documents_dir / "retry_lifecycle.pdf")
    filing = await ingest_local_file(
        session_factory,
        settings,
        file_path=str(pdf),
        company_name="Wipro Limited",
        nse_symbol="WIPRO",
        quarter="Q2 FY27",
    )

    class FlakyProvider:
        name = "flaky"
        model = "flaky-1"

        def __init__(self) -> None:
            self.fail = True

        async def complete(self, messages, **kwargs):  # noqa: ANN001, ANN003
            if self.fail:
                raise LLMError("rate limited (429)", retryable=True, retry_after=5.0)
            return await fake_provider.complete(messages, **kwargs)

        async def close(self) -> None:
            return None

    flaky = FlakyProvider()
    monkeypatch.setattr("app.pipeline.runner.build_provider", lambda _s: flaky)

    from app.pipeline.runner import process_filing

    with pytest.raises(LLMError):
        await process_filing(filing.id, session_factory=session_factory, settings=settings)

    async with session_factory() as session:
        row = await session.get(Filing, filing.id)
        assert row is not None
        assert row.state == FilingState.RETRY_WAIT
        assert row.next_retry_at is not None
        assert row.attempts == 1
        assert row.transcript is not None  # already extracted on attempt 1

    flaky.fail = False
    final_state = await process_filing(
        filing.id, session_factory=session_factory, settings=settings
    )
    assert final_state == FilingState.SUMMARIZED.value

    async with session_factory() as session:
        row = await session.get(Filing, filing.id)
        assert row is not None
        assert row.state == FilingState.SUMMARIZED
        assert row.attempts == 2
        assert row.next_retry_at is None
        assert len(row.summaries) == 1


async def test_ocr_runs_before_verify_transcript(
    session_factory, settings, monkeypatch, fake_provider
):
    """Phase 4: image-only PDF is OCR'd BEFORE verify_transcript runs."""

    import pymupdf

    doc = pymupdf.open()
    doc.new_page()
    # Blank page (no native text)
    pdf_path = settings.documents_dir / "scanned.pdf"
    doc.save(str(pdf_path))
    doc.close()

    filing = await ingest_local_file(
        session_factory,
        settings,
        file_path=str(pdf_path),
        company_name="Scanned Corp",
        nse_symbol="SCANNED",
        quarter="Q2 FY27",
    )

    from app.extract.ocr import OcrOutcome
    from app.extract.pdf_text import PageText
    from app.pipeline.runner import TerminalState, process_filing

    # Case 1: tesseract unavailable -> NEEDS_OCR (NOT rejected as not_a_transcript)
    monkeypatch.setattr("app.pipeline.runner.tesseract_available", lambda: False)
    with pytest.raises(TerminalState) as exc_info:
        await process_filing(filing.id, session_factory=session_factory, settings=settings)
    assert exc_info.value.state_value == FilingState.NEEDS_OCR.value

    # Case 2: tesseract becomes available -> OCR recovers transcript text before verify
    ocr_text = (
        "Earnings Call Transcript Q2 FY27\n"
        "Moderator: Welcome everyone to the Scanned Corp earnings call.\n"
        "CEO: Revenue was INR 1,450 crore, up 11.8% vis-a-vis Q2 FY26. We expect strong demand in H2 FY27.\n"
        "Analyst (Rohit Rao): What drove margin tailwinds?\n"
        "CFO: Product mix improvements drove the margins.\n"
    )
    monkeypatch.setattr("app.pipeline.runner.tesseract_available", lambda: True)
    monkeypatch.setattr(
        "app.pipeline.runner.extract_with_ocr_fallback",
        lambda path, pages: ([PageText(number=1, text=ocr_text, width=595, height=842)], OcrOutcome(pages_ocrd=[1], mode="ocr")),
    )
    monkeypatch.setattr("app.pipeline.runner.build_provider", lambda _s: fake_provider)

    final_state = await process_filing(
        filing.id, session_factory=session_factory, settings=settings
    )
    assert final_state == FilingState.SUMMARIZED.value


def test_metadata_separates_publication_date_from_call_date():
    """P0.5: publication/upload dates must not override or substitute call_date."""

    assert (
        parse_call_date(
            "Announcement dated November 15, 2026: Transcript of earnings call held on November 10, 2026"
        )
        == dt.date(2026, 11, 10)
    )
    assert (
        parse_call_date(
            "Transcript uploaded on November 15, 2026 for quarter ended September 30, 2026"
        )
        is None
    )
    assert (
        parse_call_date("Earnings call held on 23/10/2026")
        == dt.date(2026, 10, 23)
    )


def test_classify_real_nse_and_bse_formats():
    """Phase 3: real NSE and BSE corporate announcement phrasings."""

    nse_tx = classify_announcement(
        "Analysts/Institutional Investor Meet/Con. Call Updates",
        "Sun Pharmaceutical Industries Limited has informed the Exchange about Transcript",
    )
    assert nse_tx.is_transcript and nse_tx.actionable

    nse_audio = classify_announcement(
        "Analysts/Institutional Investor Meet/Con. Call Updates",
        "Tech Mahindra Limited has informed the Exchange about Link of Recording",
    )
    assert nse_audio.is_audio_only and not nse_audio.is_transcript

    nse_invite = classify_announcement(
        "Analysts/Institutional Investor Meet/Con. Call Updates",
        "Wipro Limited has informed the Exchange about Schedule of Analyst / Institutional Investor Meetings",
    )
    assert not nse_invite.is_transcript and not nse_invite.actionable


async def test_dedup_preserves_distinct_calls_and_revisions(session_factory):
    """Phase 5: different call dates or revised transcripts in the same quarter are preserved."""

    async with session_factory() as session:
        company = await ensure_company(
            session, WatchlistCompany(name="Wipro Limited", nse_symbol="WIPRO", bse_code="507685")
        )
        dto1 = AnnouncementDTO(
            exchange="NSE",
            external_id="101",
            company_name="Wipro Limited",
            headline="Earnings Call Transcript Q2 FY27",
            attachment_url="https://nse/call1.pdf",
            quarter_hint="Q2 FY27",
            call_date=dt.date(2026, 10, 15),
        )
        ann1, _ = await upsert_announcement(session, dto1, company)
        f1, created1 = await create_filing(
            session, announcement=ann1, company=company, dto=dto1, source=FilingSource.NSE
        )
        assert created1 and f1.state == FilingState.DISCOVERED

        # Different call_date on BSE in same quarter -> NOT blindly dropped as duplicate
        dto2 = AnnouncementDTO(
            exchange="BSE",
            external_id="102",
            company_name="Wipro Limited",
            headline="Analyst Day Transcript Q2 FY27",
            attachment_url="https://bse/call2.pdf",
            quarter_hint="Q2 FY27",
            call_date=dt.date(2026, 10, 28),
        )
        ann2, _ = await upsert_announcement(session, dto2, company)
        f2, created2 = await create_filing(
            session, announcement=ann2, company=company, dto=dto2, source=FilingSource.BSE
        )
        assert created2 and f2.state == FilingState.DISCOVERED

        # Revised transcript in same quarter -> preserved
        dto3 = AnnouncementDTO(
            exchange="BSE",
            external_id="103",
            company_name="Wipro Limited",
            headline="Revised Transcript of Earnings Call Q2 FY27",
            attachment_url="https://bse/call1-revised.pdf",
            quarter_hint="Q2 FY27",
            call_date=dt.date(2026, 10, 15),
        )
        ann3, _ = await upsert_announcement(session, dto3, company)
        f3, created3 = await create_filing(
            session, announcement=ann3, company=company, dto=dto3, source=FilingSource.BSE
        )
        assert created3 and f3.state == FilingState.DISCOVERED
        await commit_and_publish(session)


def test_grounding_whole_number_tokens_and_stopwords():
    """Phase 6: numbers_present must not let '5' match '1500', and stopwords alone fail evidence."""

    assert numbers_present("INR 1,500 crore", "Revenue was INR 1500 crore") is True
    assert numbers_present("$1,000", "It reached almost about $1,000.") is True
    assert numbers_present("6.5, 7 range", "growth is in the 6.5, 7 range") is True
    assert numbers_present("5%", "Revenue was INR 1500 crore") is False
    assert numbers_present("5%", "Margin was 5.2%") is False
    assert evidence_matches("we are in the for", "we are in the market for growth") is True
    assert evidence_matches("revenue grew 15 percent", "we are in the market for growth") is False

    warnings: list[str] = []
    compact = _compact_digest(
        {"key_metrics": [{"metric": "Rev", "value": "100"} for _ in range(50)]},
        budget=500,
        warnings=warnings,
    )
    assert len(compact) <= 500
    assert warnings


async def test_api_token_guards_ingest_endpoints(engine, monkeypatch):
    """Phase 7/10: mutating ingest endpoints require Bearer token when API_TOKEN is set."""

    monkeypatch.setenv("API_TOKEN", "super-secret-token")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            no_auth = await client.post("/api/v1/ingest/poll", json={"exchanges": ["NSE"]})
            assert no_auth.status_code == 401
            bad_auth = await client.post(
                "/api/v1/ingest/poll",
                headers={"Authorization": "Bearer wrong"},
                json={"exchanges": ["NSE"]},
            )
            assert bad_auth.status_code == 401
    finally:
        monkeypatch.delenv("API_TOKEN", raising=False)
        get_settings.cache_clear()


async def test_dispatch_due_skips_active_jobs_and_marks_exhausted(session_factory, monkeypatch):
    """P0.2: dispatch_due prevents duplicate dispatch when active Job exists and fails exhausted filings."""

    import asyncio

    async with session_factory() as session:
        company = Company(name="Recovery Ltd", slug="recovery-ltd")
        session.add(company)
        await session.flush()

        # Filing 1: stale, has active recent Job -> should NOT be re-queued
        f1 = Filing(
            company_id=company.id,
            source=FilingSource.MANUAL,
            state=FilingState.DOWNLOADING,
            last_state_change_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=1),
            attempts=1,
            max_attempts=5,
        )
        # Filing 2: stale, attempts >= max_attempts -> should transition to FAILED
        f2 = Filing(
            company_id=company.id,
            source=FilingSource.MANUAL,
            state=FilingState.RETRY_WAIT,
            next_retry_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5),
            attempts=5,
            max_attempts=5,
        )
        session.add_all([f1, f2])
        await session.flush()
        session.add(Job(kind=JobKind.PROCESS_FILING, status=JobStatus.STARTED, filing_id=f1.id))
        await session.commit()
        f1_id, f2_id = f1.id, f2.id

    from app.core.config import get_settings
    from app.worker import tasks as worker_tasks

    monkeypatch.setattr(worker_tasks, "send_process_filing", lambda _fid, **_kw: "fake-task-id")

    s = get_settings()
    orig_stale = s.stale_job_minutes
    s.stale_job_minutes = 10
    try:
        res = await asyncio.to_thread(worker_tasks.dispatch_due)
        assert f1_id not in res["revived"]
        assert f2_id in res["exhausted"]
    finally:
        s.stale_job_minutes = orig_stale

    async with session_factory() as session:
        row2 = await session.get(Filing, f2_id)
        assert row2 is not None
        assert row2.state == FilingState.FAILED


def test_sanitize_llm_items_drops_null_values_and_coerces_scalars():
    """Phase 6: null/malformed LLM items are sanitized safely before SummaryPayload validation."""

    from app.schemas.summary import SummaryPayload

    payload = {
        "schema_version": "1.1",
        "company": "Tech Mahindra Limited",
        "quarter": "Q2 FY27",
        "source": "NSE",
        "management_sentiment": {
            "overall": "positive",
            "confidence": 0.85,
            "rationale": "Revenue grew sequentially.",
        },
        "tldr": [{"point": "Revenue grew 5% QoQ", "evidence": "Revenue grew 5%", "page": "2", "junk": 1}],
        "key_metrics": [
            {"metric": "Revenue", "value": None, "context": "should drop"},
            {"metric": "PAT", "value": 1250, "page": 0},
        ],
        "notable_qa": [
            {"question": "Margin outlook?", "answer": "Targeting 15% EBIT", "asked_by": ""},
            {"question": "Empty answer", "answer": None, "asked_by": "John"},
        ],
        "segment_performance": [
            {"segment": "BFSI", "notes": None},
            {"segment": "CME", "notes": "Recovered 2%"},
        ],
    }
    warnings: list[str] = []
    _sanitize_llm_items(payload, warnings)
    validated = SummaryPayload.model_validate(payload)
    assert len(validated.tldr) == 1
    assert validated.tldr[0].page == 2
    assert len(validated.key_metrics) == 1
    assert validated.key_metrics[0].metric == "PAT"
    assert validated.key_metrics[0].value == "1250"
    assert validated.key_metrics[0].page is None
    assert len(validated.notable_qa) == 1
    assert validated.notable_qa[0].asked_by == "Analyst"
    assert len(validated.segment_performance) == 1
    assert any("dropped" in w for w in warnings)
    assert any("stripped" in w for w in warnings)
