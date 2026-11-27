"""Ingest endpoints: trigger a poll, manual URL ingest, backfill.

Mutating endpoints are guarded by ``require_api_token`` when API_TOKEN is set
in the environment (see .env.example).
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_app_settings, get_session, require_api_token
from ...core.config import Settings
from ...db.session import make_engine, make_session_factory
from ...ingest.service import ingest_manual_url, run_poll
from ...ingest.watchlist import Watchlist
from ...schemas.api import PollResult
from ...worker.tasks import send_process_filing

router = APIRouter(prefix="/ingest", tags=["ingest"])

_ALLOWED_EXCHANGES = {"NSE", "BSE"}


class PollRequest(BaseModel):
    exchanges: list[str] = Field(default=["NSE", "BSE"])


class IngestUrlRequest(BaseModel):
    url: HttpUrl
    company_name: str = Field(min_length=2, max_length=200)
    nse_symbol: str | None = Field(default=None, max_length=20)
    bse_code: str | None = Field(default=None, max_length=20)
    quarter: str | None = Field(default=None, max_length=24, pattern=r"^Q[1-4] FY\d{2}$")
    call_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    headline: str | None = Field(default=None, max_length=500)


class BackfillRequest(BaseModel):
    days: int = Field(default=5, ge=1, le=45)


async def _dispatch_filings(filing_ids: list[int]) -> int:
    queued = 0
    for filing_id in filing_ids:
        if send_process_filing(filing_id):
            queued += 1
    return queued


@router.post("/poll", dependencies=[Depends(require_api_token)])
async def trigger_poll(
    request: Request,
    body: PollRequest | None = None,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    body = body or PollRequest()
    exchanges = tuple(e.upper() for e in body.exchanges)
    if not exchanges or any(e not in _ALLOWED_EXCHANGES for e in exchanges):
        raise HTTPException(status_code=422, detail="exchanges must be a subset of ['NSE', 'BSE']")
    watchlist = Watchlist.load(settings.watchlist_path)
    engine = make_engine(settings=settings)
    session_factory = make_session_factory(engine)
    try:
        stats = await run_poll(
            session_factory, settings, watchlist, exchanges=exchanges, mode="poll"
        )
    finally:
        await engine.dispose()
    dispatched = await _dispatch_filings(stats.filings)
    return PollResult(
        announcements_seen=stats.announcements_seen,
        transcripts_found=stats.transcripts_found,
        filings_created=stats.filings_created,
        duplicates=stats.duplicates,
        filings_dispatched=dispatched,
        errors=stats.errors,
    ).model_dump()


@router.post("/url", dependencies=[Depends(require_api_token)])
async def ingest_url(
    body: IngestUrlRequest,
    settings: Settings = Depends(get_app_settings),
) -> dict:
    engine = make_engine(settings=settings)
    session_factory = make_session_factory(engine)
    try:
        filing = await ingest_manual_url(
            session_factory,
            settings,
            url=str(body.url),
            company_name=body.company_name,
            nse_symbol=body.nse_symbol,
            bse_code=body.bse_code,
            quarter=body.quarter,
            call_date=body.call_date,
            headline=body.headline,
        )
    finally:
        await engine.dispose()
    dispatched = await _dispatch_filings([filing.id])
    return {
        "filing_id": filing.id,
        "state": filing.state.value,
        "quarter": filing.quarter,
        "dispatched": bool(dispatched),
    }


@router.post("/backfill", dependencies=[Depends(require_api_token)])
async def trigger_backfill(
    body: BackfillRequest,
    settings: Settings = Depends(get_app_settings),
) -> dict:
    engine = make_engine(settings=settings)
    session_factory = make_session_factory(engine)
    try:
        stats = await run_poll(
            session_factory,
            settings,
            Watchlist.load(settings.watchlist_path),
            exchanges=("NSE", "BSE"),
            since=dt.datetime.now(dt.UTC) - dt.timedelta(days=body.days),
            mode="backfill",
        )
    finally:
        await engine.dispose()
    dispatched = await _dispatch_filings(stats.filings)
    return PollResult(
        announcements_seen=stats.announcements_seen,
        transcripts_found=stats.transcripts_found,
        filings_created=stats.filings_created,
        duplicates=stats.duplicates,
        filings_dispatched=dispatched,
        errors=stats.errors,
    ).model_dump()
