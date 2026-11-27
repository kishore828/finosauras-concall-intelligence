"""Database constraints, dedup semantics, and real-PostgreSQL parity."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db.models import Announcement, Company, Document, Filing, FilingSource, FilingState
from app.ingest.base import AnnouncementDTO
from app.ingest.service import create_filing, ensure_company, ingest_local_file, upsert_announcement
from app.ingest.watchlist import WatchlistCompany
from tests.pdf_helpers import make_transcript_pdf


async def test_announcement_dedup(session_factory):
    async with session_factory() as session:
        company = await ensure_company(
            session, WatchlistCompany(name="Wipro Limited", nse_symbol="WIPRO")
        )
        dto = AnnouncementDTO(
            exchange="NSE", external_id="999", company_name="Wipro Limited",
            headline="Transcript of earnings call", attachment_url="https://x/y.pdf",
        )
        first, created1 = await upsert_announcement(session, dto, company)
        second, created2 = await upsert_announcement(session, dto, company)
        await session.commit()
        assert created1 is True and created2 is False
        assert first.id == second.id


async def test_announcement_dedup_key_unique_constraint(session_factory):
    async with session_factory() as session:
        session.add(Announcement(exchange="NSE", dedup_key="NSE:1", headline="a"))
        session.add(Announcement(exchange="NSE", dedup_key="NSE:1", headline="b"))
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_document_sha256_unique(session_factory):
    async with session_factory() as session:
        session.add(Document(sha256="a" * 64, size_bytes=10, path="/tmp/x.pdf"))
        session.add(Document(sha256="a" * 64, size_bytes=10, path="/tmp/y.pdf"))
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_cross_exchange_duplicate_marking(session_factory):
    async with session_factory() as session:
        company = await ensure_company(
            session, WatchlistCompany(name="Wipro Limited", nse_symbol="WIPRO", bse_code="507685")
        )
        nse_dto = AnnouncementDTO(
            exchange="NSE", external_id="1", company_name="Wipro Limited",
            headline="Earnings Call Transcript Q2 FY27", attachment_url="https://nse/a.pdf",
            quarter_hint="Q2 FY27",
        )
        nse_ann, _ = await upsert_announcement(session, nse_dto, company)
        nse_filing, created = await create_filing(
            session, announcement=nse_ann, company=company, dto=nse_dto, source=FilingSource.NSE
        )
        assert created

        bse_dto = AnnouncementDTO(
            exchange="BSE", external_id="2", company_name="Wipro Limited",
            headline="Wipro - 507685 - Earnings Call Transcript Q2 FY27",
            attachment_url="https://bse/a.pdf", quarter_hint="Q2 FY27",
        )
        bse_ann, _ = await upsert_announcement(session, bse_dto, company)
        bse_filing, created = await create_filing(
            session, announcement=bse_ann, company=company, dto=bse_dto, source=FilingSource.BSE
        )
        await session.commit()
        assert bse_filing.state == FilingState.DUPLICATE
        assert bse_filing.duplicate_of_filing_id == nse_filing.id


async def test_ingest_local_file_dedup_and_document_link(session_factory, settings):
    pdf = make_transcript_pdf(settings.documents_dir / "sample.pdf")

    async with session_factory() as session:
        count_before = (
            await session.execute(select(func.count()).select_from(Company))
        ).scalar()

    filing1 = await ingest_local_file(
        session_factory, settings, file_path=str(pdf),
        company_name="Wipro Limited", nse_symbol="WIPRO", quarter="Q2 FY27",
        source_url="https://ir.example.com/q2.pdf",
    )
    filing2 = await ingest_local_file(
        session_factory, settings, file_path=str(pdf),
        company_name="Wipro Limited", nse_symbol="WIPRO", quarter="Q2 FY27",
        source_url="https://ir.example.com/q2.pdf",
    )
    assert filing1.id == filing2.id
    assert filing2.source_url == "https://ir.example.com/q2.pdf"
    assert filing1.documents, "offline ingest must link the document"

    async with session_factory() as session:
        count_after = (
            await session.execute(select(func.count()).select_from(Company))
        ).scalar()
        docs = (await session.execute(select(func.count()).select_from(Document))).scalar()
    assert count_after == count_before + 1  # one company created, reused after
    assert docs == 1  # content-addressed: identical bytes stored once


@pytest.mark.postgres
@pytest.mark.skipif(
    not __import__("os").environ.get("TEST_POSTGRES_URL"),
    reason="TEST_POSTGRES_URL not set (no live PostgreSQL for this run)",
)
async def test_models_work_on_real_postgres():
    """Runs only when TEST_POSTGRES_URL points at a live server."""
    import os

    from sqlalchemy.ext.asyncio import create_async_engine
    from app.db.base import Base

    engine = create_async_engine(os.environ["TEST_POSTGRES_URL"])
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        async with engine.begin() as conn:
            from sqlalchemy import text

            tables = (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema='public'"
                    )
                )
            ).scalars().all()
        expected = {
            "companies", "exchange_identifiers", "announcements", "filings",
            "documents", "filing_documents", "transcripts", "summaries",
            "jobs", "processing_errors", "audit_records", "ingestion_runs",
        }
        assert expected <= set(tables), f"missing tables: {expected - set(tables)}"
    finally:
        await engine.dispose()
