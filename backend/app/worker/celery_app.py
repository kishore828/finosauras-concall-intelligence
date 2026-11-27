"""Celery application: Redis broker/backend, beat schedule for polling.

The worker pool uses threads so each task can drive its own asyncio event
loop (the pipeline is async end to end). Engines are created per task run -
cheap at this volume and immune to cross-thread event-loop issues.
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab  # noqa: F401  (kept for operators)

from ..core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "concall_intel",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.worker.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    result_expires=86400,
    worker_concurrency=settings.worker_concurrency,
    task_default_queue="concall",
)

celery_app.conf.beat_schedule = {
    "poll-exchanges": {
        "task": "app.worker.tasks.poll_exchanges",
        "schedule": float(max(15, settings.poll_interval_seconds)),
    },
    "dispatch-due": {
        "task": "app.worker.tasks.dispatch_due",
        "schedule": 20.0,
    },
    "heartbeat": {
        "task": "app.worker.tasks.heartbeat",
        "schedule": 60.0,
    },
}
