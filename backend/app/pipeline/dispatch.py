"""Dispatch: send filings to Celery when available, run inline otherwise.

The API process and the CLI can both create filings. When a worker (Redis +
Celery) is reachable, work is queued; otherwise the same runner executes
inline so a single-process deployment still works end to end.
"""

from __future__ import annotations

from ..core.config import Settings
from ..core.logging import get_logger
from .runner import process_filing

logger = get_logger(__name__)


def enqueue_process_filing(filing_id: int, settings: Settings) -> str | None:
    """Try to queue via Celery; return the task id or None when unavailable."""

    try:
        from ..worker.celery_app import celery_app

        result = celery_app.send_task(
            "app.worker.tasks.process_filing", args=[filing_id]
        )
        return result.id
    except Exception as exc:  # noqa: BLE001 - broker absence is a normal mode
        logger.warning("celery dispatch unavailable (%s); will run inline", exc)
        return None


async def run_inline(filing_id: int, settings: Settings) -> str:
    """Process a filing in the current process (no broker required)."""

    from ..db.session import make_engine, make_session_factory

    settings.ensure_dirs()
    engine = make_engine(settings=settings)
    session_factory = make_session_factory(engine)
    try:
        return await process_filing(filing_id, session_factory=session_factory, settings=settings)
    finally:
        await engine.dispose()


async def process_filing_with_fallback(filing_id: int, settings: Settings) -> str:
    """Queue via Celery when possible, otherwise run inline and return state."""

    if settings.environment.value != "test":
        task_id = enqueue_process_filing(filing_id, settings)
        if task_id:
            return "queued"
    return await run_inline(filing_id, settings)
