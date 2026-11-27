"""Announcement endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_session
from ...db.models import Announcement, Exchange
from ...schemas.api import AnnouncementOut, Page

router = APIRouter(tags=["announcements"])


@router.get("/announcements")
async def list_announcements(
    session: AsyncSession = Depends(get_session),
    transcript_only: bool = Query(True),
    exchange: str | None = Query(None, max_length=10),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    stmt = select(Announcement).order_by(Announcement.posted_at.desc().nullslast())
    count_stmt = select(func.count()).select_from(Announcement)
    conditions: list = []
    if transcript_only:
        conditions.append(Announcement.is_transcript)
    if exchange:
        try:
            conditions.append(Announcement.exchange == Exchange(exchange.upper()))
        except ValueError:
            conditions.append(Announcement.exchange == exchange.upper())  # type: ignore[arg-type]
    for condition in conditions:
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    total = (await session.execute(count_stmt)).scalar() or 0
    announcements = (
        await session.execute(stmt.offset(offset).limit(limit))
    ).scalars().all()
    return {
        "page": Page(total=total, limit=limit, offset=offset).model_dump(),
        "items": [
            AnnouncementOut(
                id=a.id,
                exchange=a.exchange.value,
                external_id=a.external_id,
                company_id=a.company_id,
                headline=a.headline,
                subcategory=a.subcategory,
                posted_at=a.posted_at,
                attachment_url=a.attachment_url,
                is_transcript=a.is_transcript,
                is_audio_only=a.is_audio_only,
                quarter_hint=a.quarter_hint,
                call_date=a.call_date,
            ).model_dump(mode="json")
            for a in announcements
        ],
    }
