"""Celery tasks.

Every task is a thin synchronous wrapper that drives the async pipeline via
``asyncio.run`` and creates its own database engine, so tasks are safe under
the thread pool. Retry policy: the jobs table is the durable record; Celery
retries retryable failures with bounded exponential backoff + jitter, and
``dispatch_due`` reconciles anything stuck or waiting for retry.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import random

from sqlalchemy import func, or_, select

from ..core.config import get_settings
from ..core.errors import AppError, UpstreamUnavailableError
from ..core.logging import get_logger
from ..db.models import Filing, FilingState, Job, JobKind, JobStatus
from ..db.session import make_engine, make_session_factory, session_scope
from .celery_app import celery_app

logger = get_logger(__name__)

_RETRYABLE = (UpstreamUnavailableError, ConnectionError, TimeoutError, OSError)


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, AppError):
        return bool(getattr(exc, "retryable", False))
    return isinstance(exc, (ConnectionError, TimeoutError, OSError))


def _retry_countdown(exc: Exception, attempt: int, base_s: int) -> int:
    delay = min(900.0, float(base_s) * (2 ** max(0, attempt - 1)))
    delay += random.uniform(0.0, max(1.0, delay * 0.15))
    retry_after = getattr(exc, "retry_after", None)
    if isinstance(retry_after, (int, float)) and retry_after > 0:
        delay = max(delay, min(900.0, float(retry_after)))
    return max(1, int(round(delay)))


async def _record_job(
    filing_id: int,
    status: JobStatus,
    *,
    attempt: int = 1,
    error: str | None = None,
    celery_id: str | None = None,
    run_after: dt.datetime | None = None,
) -> None:
    settings = get_settings()
    engine = make_engine(settings=settings)
    factory = make_session_factory(engine)
    try:
        async with session_scope(factory) as session:
            now = dt.datetime.now(dt.UTC)
            session.add(
                Job(
                    kind=JobKind.PROCESS_FILING,
                    status=status,
                    celery_id=celery_id,
                    filing_id=filing_id,
                    attempts=attempt,
                    max_attempts=settings.job_max_attempts,
                    run_after=run_after or now,
                    started_at=now if status == JobStatus.STARTED else None,
                    finished_at=(
                        now if status in {JobStatus.SUCCESS, JobStatus.FAILURE} else None
                    ),
                    last_error=error[:500] if error else None,
                )
            )
    finally:
        await engine.dispose()


async def _run_process_filing(filing_id: int) -> str:
    from ..pipeline.runner import TerminalState, process_filing

    settings = get_settings()
    engine = make_engine(settings=settings)
    session_factory = make_session_factory(engine)
    try:
        try:
            return await process_filing(filing_id, session_factory=session_factory, settings=settings)
        except TerminalState as exc:
            logger.info("filing %d reached terminal state %s", filing_id, exc.state_value)
            return exc.state_value
    finally:
        await engine.dispose()


@celery_app.task(bind=True, name="app.worker.tasks.process_filing", acks_late=True)
def process_filing(self, filing_id: int) -> dict:  # noqa: ANN001
    settings = get_settings()
    attempt = (self.request.retries or 0) + 1
    task_id = getattr(self.request, "id", None)
    try:
        asyncio.run(_record_job(filing_id, JobStatus.STARTED, attempt=attempt, celery_id=task_id))
        final_state = asyncio.run(_run_process_filing(filing_id))
        asyncio.run(_record_job(filing_id, JobStatus.SUCCESS, attempt=attempt, celery_id=task_id))
        return {"filing_id": filing_id, "status": "done", "state": final_state}
    except _RETRYABLE as exc:
        if _is_retryable(exc) and attempt < settings.job_max_attempts:
            countdown = _retry_countdown(exc, attempt, settings.retry_backoff_base_s)
            run_after = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=countdown)
            logger.warning(
                "filing %d attempt %d failed (%s); retrying in %ds",
                filing_id,
                attempt,
                exc,
                countdown,
            )
            asyncio.run(
                _record_job(
                    filing_id,
                    JobStatus.RETRY,
                    attempt=attempt,
                    error=str(exc),
                    celery_id=task_id,
                    run_after=run_after,
                )
            )
            raise self.retry(countdown=countdown, exc=exc) from exc
        logger.exception("filing %d exhausted retries or hit permanent error", filing_id)
        asyncio.run(
            _record_job(
                filing_id,
                JobStatus.FAILURE,
                attempt=attempt,
                error=str(exc),
                celery_id=task_id,
            )
        )
        raise
    except Exception as exc:
        logger.exception("filing %d failed permanently", filing_id)
        asyncio.run(
            _record_job(
                filing_id,
                JobStatus.FAILURE,
                attempt=attempt,
                error=str(exc),
                celery_id=task_id,
            )
        )
        raise


def send_process_filing(filing_id: int, *, countdown: int | None = None) -> str | None:
    """Queue a filing for processing; None when the broker is unavailable."""

    try:
        kwargs = {"countdown": countdown} if countdown and countdown > 0 else {}
        result = celery_app.send_task(
            "app.worker.tasks.process_filing",
            args=[filing_id],
            **kwargs,
        )
        return result.id
    except Exception as exc:  # noqa: BLE001 - broker absence is a normal mode
        logger.warning("could not enqueue filing %d: %s", filing_id, exc)
        return None


@celery_app.task(bind=True, name="app.worker.tasks.poll_exchanges")
def poll_exchanges(self) -> dict:  # noqa: ANN001
    from ..ingest.service import run_poll
    from ..ingest.watchlist import Watchlist

    settings = get_settings()
    watchlist = Watchlist.load(settings.watchlist_path)
    engine = make_engine(settings=settings)
    session_factory = make_session_factory(engine)

    async def _poll() -> list[int]:
        stats = await run_poll(session_factory, settings, watchlist)
        logger.info(
            "poll done: seen=%d transcripts=%d created=%d dup=%d errors=%s",
            stats.announcements_seen,
            stats.transcripts_found,
            stats.filings_created,
            stats.duplicates,
            stats.errors,
        )
        return stats.filings

    try:
        filing_ids = asyncio.run(_poll())
    finally:
        asyncio.run(engine.dispose())
    queued = [send_process_filing(filing_id) for filing_id in filing_ids]
    return {"filings": len(filing_ids), "queued": sum(1 for q in queued if q)}


@celery_app.task(bind=True, name="app.worker.tasks.dispatch_due")
def dispatch_due(self) -> dict:  # noqa: ANN001
    """Reconciliation sweep: revive stale transient filings and due retries."""

    from ..pipeline.states import commit_and_publish, transition

    settings = get_settings()
    engine = make_engine(settings=settings)
    factory = make_session_factory(engine)

    async def _reconcile() -> tuple[list[int], list[int]]:
        now = dt.datetime.now(dt.UTC)
        stale_cutoff = now - dt.timedelta(minutes=settings.stale_job_minutes)
        in_flight = [
            state for state in FilingState.transient() if state != FilingState.RETRY_WAIT
        ]
        revived: list[int] = []
        exhausted: list[int] = []

        async with factory() as session:
            result = await session.execute(
                select(Filing).where(
                    or_(
                        (
                            Filing.state.in_(in_flight)
                            & (
                                func.coalesce(
                                    Filing.last_state_change_at, Filing.discovered_at
                                )
                                < stale_cutoff
                            )
                        ),
                        (
                            (Filing.state == FilingState.RETRY_WAIT)
                            & or_(
                                Filing.next_retry_at <= now,
                                Filing.next_retry_at.is_(None)
                                & (
                                    func.coalesce(
                                        Filing.last_state_change_at, Filing.discovered_at
                                    )
                                    < stale_cutoff
                                ),
                            )
                        ),
                    )
                )
            )
            filings = result.scalars().all()
            for filing in filings:
                # Prevent duplicate dispatch if an active job was recently queued/started.
                active_job = (
                    await session.execute(
                        select(Job)
                        .where(
                            Job.filing_id == filing.id,
                            Job.status.in_([JobStatus.QUEUED, JobStatus.STARTED]),
                            Job.created_at >= stale_cutoff,
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if active_job is not None:
                    continue

                if filing.attempts >= filing.max_attempts:
                    filing.failure_reason = (
                        filing.failure_reason
                        or "exhausted max attempts during stale/retry reconciliation"
                    )
                    await transition(
                        session,
                        filing,
                        FilingState.FAILED,
                        message="exhausted max retry attempts",
                    )
                    exhausted.append(filing.id)
                    continue

                filing.next_retry_at = None
                await transition(
                    session,
                    filing,
                    FilingState.QUEUED,
                    message="requeued by reconciliation sweep",
                )
                session.add(
                    Job(
                        kind=JobKind.PROCESS_FILING,
                        status=JobStatus.QUEUED,
                        filing_id=filing.id,
                        attempts=filing.attempts,
                        max_attempts=filing.max_attempts,
                        run_after=now,
                    )
                )
                revived.append(filing.id)
            await commit_and_publish(session)
            return revived, exhausted

    try:
        revived, exhausted = asyncio.run(_reconcile())
    finally:
        asyncio.run(engine.dispose())

    dispatched: list[int] = []
    for filing_id in revived:
        logger.warning("reviving stale/due filing %d", filing_id)
        if send_process_filing(filing_id):
            dispatched.append(filing_id)
    return {"revived": revived, "dispatched": dispatched, "exhausted": exhausted}


@celery_app.task(name="app.worker.tasks.heartbeat")
def heartbeat() -> dict:
    try:
        import redis as redis_lib

        settings = get_settings()
        client = redis_lib.Redis.from_url(settings.redis_url)
        client.setex("concall:heartbeat", 120, dt.datetime.now(dt.UTC).isoformat())
        return {"ok": True}
    except Exception:  # noqa: BLE001
        logger.warning("heartbeat could not reach redis", exc_info=True)
        return {"ok": False}


@celery_app.task(bind=True, name="app.worker.tasks.backfill")
def backfill(self, days: int | None = None) -> dict:  # noqa: ANN001
    from ..ingest.service import run_poll
    from ..ingest.watchlist import Watchlist

    settings = get_settings()
    if days:
        settings.backfill_days = days
    watchlist = Watchlist.load(settings.watchlist_path)
    engine = make_engine(settings=settings)
    session_factory = make_session_factory(engine)

    async def _run() -> list[int]:
        stats = await run_poll(session_factory, settings, watchlist, mode="backfill")
        return stats.filings

    try:
        filing_ids = asyncio.run(_run())
    finally:
        asyncio.run(engine.dispose())
    queued = [send_process_filing(filing_id) for filing_id in filing_ids]
    return {"filings": len(filing_ids), "queued": sum(1 for q in queued if q)}
