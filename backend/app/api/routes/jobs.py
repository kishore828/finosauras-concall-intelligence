"""Job endpoints (processing status visibility)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_session
from ...db.models import Job
from ...schemas.api import JobOut, Page

router = APIRouter(tags=["jobs"])


@router.get("/jobs")
async def list_jobs(
    session: AsyncSession = Depends(get_session),
    status: str | None = Query(None, max_length=20),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    stmt = select(Job).order_by(Job.id.desc())
    count_stmt = select(func.count()).select_from(Job)
    if status:
        stmt = stmt.where(Job.status == status)
        count_stmt = count_stmt.where(Job.status == status)
    total = (await session.execute(count_stmt)).scalar() or 0
    jobs = (await session.execute(stmt.offset(offset).limit(limit))).scalars().all()
    return {
        "page": Page(total=total, limit=limit, offset=offset).model_dump(),
        "items": [
            JobOut(
                id=job.id,
                kind=job.kind.value,
                status=job.status.value,
                filing_id=job.filing_id,
                attempts=job.attempts,
                run_after=job.run_after,
                started_at=job.started_at,
                finished_at=job.finished_at,
                last_error=job.last_error,
            ).model_dump(mode="json")
            for job in jobs
        ],
    }
