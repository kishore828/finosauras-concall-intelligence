"""Filing endpoints: list, detail, transcript text, markdown summary, PDF."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_session
from ...db.models import Announcement, Company, Filing, Summary
from ...schemas.api import FilingOut, Page

router = APIRouter(tags=["filings"])


def _serialize(filing: Filing, company: Company | None, *, has_summary: bool) -> dict:
    document_sha = filing.documents[0].sha256 if filing.documents else None
    return FilingOut(
        id=filing.id,
        company_id=filing.company_id,
        company_name=company.name if company else None,
        state=filing.state.value,
        quarter=filing.quarter,
        call_date=filing.call_date,
        source=filing.source.value,
        source_url=filing.source_url,
        discovered_at=filing.discovered_at,
        completed_at=filing.completed_at,
        attempts=filing.attempts,
        error_count=filing.error_count,
        failure_reason=filing.failure_reason,
        needs_ocr=filing.needs_ocr,
        is_audio_only=filing.is_audio_only,
        duplicate_of_filing_id=filing.duplicate_of_filing_id,
        document_sha256=document_sha,
        has_summary=has_summary,
    ).model_dump()


async def _latest_summary_filing_ids(session: AsyncSession) -> set[int]:
    rows = await session.execute(select(Summary.filing_id).where(Summary.is_latest))
    return {row[0] for row in rows.all()}


async def _load_filing(session: AsyncSession, filing_id: int) -> tuple[Filing, Company | None]:
    filing = await session.get(Filing, filing_id)
    if filing is None:
        raise HTTPException(status_code=404, detail="filing not found")
    company = await session.get(Company, filing.company_id)
    return filing, company


@router.get("/filings")
async def list_filings(
    session: AsyncSession = Depends(get_session),
    state: str | None = Query(None, max_length=40),
    company_id: int | None = Query(None, ge=1),
    quarter: str | None = Query(None, max_length=24),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    stmt = select(Filing).order_by(Filing.discovered_at.desc())
    count_stmt = select(func.count()).select_from(Filing)
    conditions = []
    if state:
        conditions.append(Filing.state == state)
    if company_id:
        conditions.append(Filing.company_id == company_id)
    if quarter:
        conditions.append(Filing.quarter == quarter)
    for condition in conditions:
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    total = (await session.execute(count_stmt)).scalar() or 0
    filings = (await session.execute(stmt.offset(offset).limit(limit))).scalars().all()
    companies = {
        company.id: company
        for company in (
            await session.execute(
                select(Company).where(
                    Company.id.in_({f.company_id for f in filings} or {0})
                )
            )
        ).scalars().all()
    }
    summary_ids = await _latest_summary_filing_ids(session)
    return {
        "page": Page(total=total, limit=limit, offset=offset).model_dump(),
        "items": [
            _serialize(
                filing,
                companies.get(filing.company_id),
                has_summary=filing.id in summary_ids,
            )
            for filing in filings
        ],
    }


@router.get("/filings/{filing_id}")
async def get_filing(
    filing_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict:
    filing, company = await _load_filing(session, filing_id)
    announcement = (
        await session.get(Announcement, filing.announcement_id)
        if filing.announcement_id
        else None
    )
    latest = (
        await session.execute(
            select(Summary)
            .where(Summary.filing_id == filing.id, Summary.is_latest)
            .order_by(Summary.id.desc())
        )
    ).scalars().first()
    data = _serialize(
        filing, company, has_summary=bool(latest)
    )
    data["announcement"] = {
        "id": announcement.id,
        "headline": announcement.headline,
        "posted_at": announcement.posted_at.isoformat() if announcement.posted_at else None,
        "subcategory": announcement.subcategory,
    } if announcement else None
    data["transcript"] = {
        "n_pages": filing.transcript.n_pages,
        "word_count": filing.transcript.word_count,
        "speaker_count": filing.transcript.speaker_count,
        "extraction_mode": filing.transcript.extraction_mode.value,
    } if filing.transcript else None
    data["latest_summary_id"] = latest.id if latest else None
    return data


@router.get("/filings/{filing_id}/summary.md", response_class=PlainTextResponse)
async def get_filing_markdown(
    filing_id: int,
    session: AsyncSession = Depends(get_session),
) -> str:
    filing, _ = await _load_filing(session, filing_id)
    latest = (
        await session.execute(
            select(Summary)
            .where(Summary.filing_id == filing.id, Summary.is_latest)
            .order_by(Summary.id.desc())
        )
    ).scalars().first()
    if latest is None or not latest.markdown:
        raise HTTPException(status_code=404, detail="no summary available for this filing")
    return latest.markdown


@router.get("/filings/{filing_id}/transcript.txt", response_class=PlainTextResponse)
async def get_filing_transcript(
    filing_id: int,
    session: AsyncSession = Depends(get_session),
) -> str:
    filing, _ = await _load_filing(session, filing_id)
    if filing.transcript is None:
        raise HTTPException(status_code=404, detail="transcript not extracted yet")
    return filing.transcript.cleaned_text


@router.get("/filings/{filing_id}/document.pdf", response_class=FileResponse)
async def get_filing_document(
    filing_id: int,
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    filing, _ = await _load_filing(session, filing_id)
    if not filing.documents:
        raise HTTPException(status_code=404, detail="document not downloaded yet")
    document = filing.documents[0]
    return FileResponse(
        document.path,
        media_type="application/pdf",
        filename=f"filing-{filing.id}-{document.sha256[:12]}.pdf",
    )
