"""Health endpoints (used by Docker healthchecks and uptime monitors).

Distinguishes API process liveness (/health/live) from infrastructure &
ingestion pipeline readiness (/health/ready).
"""

from __future__ import annotations

import contextlib

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ...api.deps import get_app_settings, get_session
from ...core.config import Settings
from ...db.models import IngestionRun

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def liveness() -> dict:
    return {"status": "alive"}


@router.get("/health/ready")
async def readiness(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    db_ok = False
    redis_ok = False
    worker_ok = False
    ingestion_status: str = "no_poll_yet"
    ingestion_errors: list[str] = []

    with contextlib.suppress(Exception):
        await session.execute(text("SELECT 1"))
        db_ok = True

    if db_ok:
        with contextlib.suppress(Exception):
            last_run = (
                await session.execute(
                    select(IngestionRun).order_by(IngestionRun.id.desc()).limit(1)
                )
            ).scalars().first()
            if last_run is not None:
                ingestion_status = last_run.status
                detail = last_run.detail or {}
                if isinstance(detail, dict):
                    ingestion_errors = list(detail.get("errors") or [])

    with contextlib.suppress(Exception):
        import redis as redis_lib

        client = redis_lib.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        redis_ok = bool(client.ping())
        if redis_ok:
            worker_ok = bool(client.get("concall:heartbeat"))

    checks = {
        "database": db_ok,
        "redis": redis_ok,
        "worker_heartbeat": worker_ok,
        "ingestion": ingestion_status,
    }
    if ingestion_errors:
        checks["ingestion_errors"] = ingestion_errors
    return {
        "status": "ready" if db_ok and redis_ok else "degraded",
        "checks": checks,
    }
