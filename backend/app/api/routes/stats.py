"""Dashboard statistics endpoint."""

from __future__ import annotations

import contextlib

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_app_settings, get_session
from ...core.config import Settings
from ...db.models import (
    Announcement,
    Company,
    Document,
    Filing,
    IngestionRun,
    Summary,
    Transcript,
)
from ...schemas.api import IngestionRunOut, StatsOut

router = APIRouter(tags=["stats"])


@router.get("/stats")
async def dashboard_stats(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    filings_by_state: dict[str, int] = {}
    rows = await session.execute(select(Filing.state, func.count()).group_by(Filing.state))
    for state, count in rows.all():
        filings_by_state[state.value] = count

    last_poll = (
        await session.execute(
            select(IngestionRun).order_by(IngestionRun.id.desc()).limit(1)
        )
    ).scalars().first()

    heartbeat: str | None = None
    with contextlib.suppress(Exception):
        import redis as redis_lib

        client = redis_lib.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        raw_hb = client.get("concall:heartbeat")
        if isinstance(raw_hb, bytes):
            heartbeat = raw_hb.decode("utf-8", errors="replace")
        elif isinstance(raw_hb, str):
            heartbeat = raw_hb

    async def _count(stmt) -> int:  # noqa: ANN001
        return (await session.execute(stmt)).scalar() or 0

    last_poll_out = (
        IngestionRunOut(
            id=last_poll.id,
            exchange=last_poll.exchange.value if last_poll.exchange else None,
            mode=last_poll.mode,
            started_at=last_poll.started_at,
            finished_at=last_poll.finished_at,
            status=last_poll.status,
            announcements_seen=last_poll.announcements_seen,
            transcripts_found=last_poll.transcripts_found,
            filings_created=last_poll.filings_created,
            duplicates=last_poll.duplicates,
        )
        if last_poll
        else None
    )

    stats = StatsOut(
        companies=await _count(select(func.count()).select_from(Company)),
        filings_total=await _count(select(func.count()).select_from(Filing)),
        filings_by_state=filings_by_state,
        summaries_total=await _count(select(func.count()).select_from(Summary)),
        transcripts_total=await _count(select(func.count()).select_from(Transcript)),
        announcements_total=await _count(select(func.count()).select_from(Announcement)),
        documents_total=await _count(select(func.count()).select_from(Document)),
        last_poll=last_poll_out,
        worker_heartbeat=heartbeat,
    )
    return stats.model_dump(mode="json")
