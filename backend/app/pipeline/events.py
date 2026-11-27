"""Real-time event bus: in-process fan-out plus Redis pub/sub.

The API process (WebSocket/SSE endpoints) and the worker process publish and
subscribe through the same channel, so UIs receive pipeline events no matter
which process produced them. Redis unavailability degrades gracefully to
in-process delivery only.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from ..core.config import Settings, get_settings
from ..core.logging import get_logger
from ..schemas.summary import SUMMARY_SCHEMA_VERSION

logger = get_logger(__name__)

DEFAULT_CHANNEL = "concall:events"


@dataclass
class PipelineEvent:
    type: str
    message: str = ""
    filing_id: int | None = None
    company_id: int | None = None
    company: str | None = None
    state: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    schema_version: str = SUMMARY_SCHEMA_VERSION
    ts: str = field(default_factory=lambda: dt.datetime.now(dt.UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, default=str)


def build_summary_created_event(
    *,
    filing_id: int,
    summary_id: int,
    company_id: int,
    company: str,
    nse_symbol: str | None,
    bse_code: str | None,
    quarter: str | None,
    source_exchange: str,
    source_url: str | None,
    summary_payload: dict[str, Any],
) -> PipelineEvent:
    """Build the canonical post-commit ``summary.created`` WebSocket/SSE event."""

    return PipelineEvent(
        type="summary.created",
        message=f"summary ready for {company} ({quarter or 'unknown quarter'})",
        filing_id=filing_id,
        company_id=company_id,
        company=company,
        state="summarized",
        schema_version=SUMMARY_SCHEMA_VERSION,
        data={
            "summary_id": summary_id,
            "filing_id": filing_id,
            "company_id": company_id,
            "company": {
                "id": company_id,
                "name": company,
                "nse_symbol": nse_symbol,
                "bse_code": bse_code,
            },
            "quarter": quarter,
            "source_exchange": source_exchange,
            "source_url": source_url,
            "schema_version": SUMMARY_SCHEMA_VERSION,
            "summary": summary_payload,
        },
    )


class EventBus:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.channel = DEFAULT_CHANNEL
        self._subscribers: list[asyncio.Queue[dict]] = []
        self._redis: Any = None
        self._redis_task: asyncio.Task | None = None

    async def _get_redis(self) -> Any:
        if self._redis is None:
            import redis.asyncio as aioredis

            with contextlib.suppress(Exception):
                self._redis = aioredis.from_url(
                    self.settings.redis_url, decode_responses=True
                )
        return self._redis

    def subscribe(self) -> asyncio.Queue[dict]:
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=500)
        self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict]) -> None:
        with contextlib.suppress(ValueError):
            self._subscribers.remove(queue)

    async def publish(self, event: PipelineEvent) -> None:
        payload = event.to_dict()
        for queue in list(self._subscribers):
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(payload)
        redis = await self._get_redis()
        if redis is not None:
            with contextlib.suppress(Exception):
                await redis.publish(self.channel, event.to_json())

    async def listen_from_redis(self) -> None:
        """Forward Redis events to local subscribers (API process side)."""

        redis = await self._get_redis()
        if redis is None:
            return
        with contextlib.suppress(Exception):
            pubsub = redis.pubsub()
            await pubsub.subscribe(self.channel)
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                try:
                    payload = json.loads(message.get("data") or "{}")
                except json.JSONDecodeError:
                    continue
                for queue in list(self._subscribers):
                    with contextlib.suppress(asyncio.QueueFull):
                        queue.put_nowait(payload)

    def start_redis_listener(self) -> None:
        if self._redis_task is None:
            self._redis_task = asyncio.create_task(self.listen_from_redis())

    async def stop(self) -> None:
        if self._redis_task is not None:
            self._redis_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._redis_task
            self._redis_task = None
        if self._redis is not None:
            with contextlib.suppress(Exception):
                await self._redis.aclose()
            self._redis = None


bus = EventBus()
