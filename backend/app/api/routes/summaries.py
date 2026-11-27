"""Summary endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_session
from ...db.models import Summary
from ...schemas.api import Page

router = APIRouter(tags=["summaries"])


def _meta(summary: Summary) -> dict:
    return {
        "id": summary.id,
        "filing_id": summary.filing_id,
        "company_id": summary.company_id,
        "quarter": summary.quarter,
        "schema_version": summary.schema_version,
        "is_latest": summary.is_latest,
        "provider": summary.provider,
        "model": summary.model,
        "prompt_version": summary.prompt_version,
        "created_at": summary.created_at.isoformat() if summary.created_at else None,
    }


@router.get("/summaries")
async def list_summaries(
    session: AsyncSession = Depends(get_session),
    company_id: int | None = Query(None, ge=1),
    latest_only: bool = Query(True),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    stmt = select(Summary).order_by(Summary.created_at.desc())
    count_stmt = select(func.count()).select_from(Summary)
    if company_id:
        stmt = stmt.where(Summary.company_id == company_id)
        count_stmt = count_stmt.where(Summary.company_id == company_id)
    if latest_only:
        stmt = stmt.where(Summary.is_latest)
        count_stmt = count_stmt.where(Summary.is_latest)
    total = (await session.execute(count_stmt)).scalar() or 0
    summaries = (await session.execute(stmt.offset(offset).limit(limit))).scalars().all()
    return {
        "page": Page(total=total, limit=limit, offset=offset).model_dump(),
        "items": [
            {
                **_meta(summary),
                "tldr": (summary.payload or {}).get("tldr", []),
                "sentiment": (summary.payload or {}).get("management_sentiment"),
            }
            for summary in summaries
        ],
    }


@router.get("/summaries/{summary_id}")
async def get_summary(summary_id: int, session: AsyncSession = Depends(get_session)) -> dict:
    summary = await session.get(Summary, summary_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="summary not found")
    return {
        **_meta(summary),
        "payload": summary.payload,
        "markdown_url": f"/api/v1/filings/{summary.filing_id}/summary.md",
    }
