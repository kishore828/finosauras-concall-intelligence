"""Company endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_session
from ...db.models import Company, Filing, Summary
from ...schemas.api import CompanyOut, Page

router = APIRouter(tags=["companies"])


def _serialize(company: Company, filings_count: int, latest_summary_id: int | None) -> dict:
    nse = bse = None
    for identifier in company.identifiers:
        if identifier.kind.value == "nse_symbol":
            nse = identifier.value
        elif identifier.kind.value == "bse_code":
            bse = identifier.value
    return CompanyOut(
        id=company.id,
        name=company.name,
        slug=company.slug,
        sector=company.sector,
        nse_symbol=nse,
        bse_code=bse,
        filings_count=filings_count,
        latest_summary_id=latest_summary_id,
    ).model_dump()


async def _filings_counts(session: AsyncSession) -> dict[int, int]:
    rows = await session.execute(
        select(Filing.company_id, func.count()).group_by(Filing.company_id)
    )
    return dict(rows.all())


async def _latest_summary_ids(session: AsyncSession) -> dict[int, int]:
    rows = await session.execute(
        select(Summary.company_id, func.max(Summary.id))
        .where(Summary.is_latest)
        .group_by(Summary.company_id)
    )
    return dict(rows.all())


@router.get("/companies")
async def list_companies(
    session: AsyncSession = Depends(get_session),
    search: str | None = Query(None, max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    stmt = select(Company).order_by(Company.name)
    count_stmt = select(func.count()).select_from(Company)
    if search:
        pattern = f"%{search.strip()}%"
        condition = or_(Company.name.ilike(pattern), Company.slug.ilike(pattern))
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    total = (await session.execute(count_stmt)).scalar() or 0
    result = await session.execute(stmt.offset(offset).limit(limit))
    companies = result.scalars().unique().all()
    filings_counts = await _filings_counts(session)
    latest_summaries = await _latest_summary_ids(session)
    return {
        "page": Page(total=total, limit=limit, offset=offset).model_dump(),
        "items": [
            _serialize(company, filings_counts.get(company.id, 0), latest_summaries.get(company.id))
            for company in companies
        ],
    }


@router.get("/companies/{company_id}")
async def get_company(
    company_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict:
    company = await session.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="company not found")
    filings_count = (
        await session.execute(
            select(func.count()).select_from(Filing).where(Filing.company_id == company_id)
        )
    ).scalar() or 0
    latest_summary_id = (
        await session.execute(
            select(func.max(Summary.id)).where(
                Summary.company_id == company_id, Summary.is_latest
            )
        )
    ).scalar()
    return _serialize(company, filings_count, latest_summary_id)
