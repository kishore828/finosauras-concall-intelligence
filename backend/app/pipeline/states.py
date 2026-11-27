"""Filing state transitions with audit trail and post-commit event publication."""

from __future__ import annotations

import datetime as dt

from sqlalchemy.ext.asyncio import AsyncSession

from ..core.logging import get_logger
from ..db.models import AuditRecord, Filing, FilingState
from .events import PipelineEvent, bus

logger = get_logger(__name__)

_PENDING_KEY = "_pending_pipeline_events"


def queue_event(session: AsyncSession, event: PipelineEvent) -> None:
    """Attach an event to the session to be published only after commit."""

    pending = session.info.setdefault(_PENDING_KEY, [])
    pending.append(event)


def clear_queued_events(session: AsyncSession) -> None:
    """Discard queued events when a transaction rolls back."""

    session.info.pop(_PENDING_KEY, None)


async def publish_queued_events(session: AsyncSession) -> None:
    """Publish all events accumulated in the just-committed transaction."""

    pending: list[PipelineEvent] = session.info.pop(_PENDING_KEY, [])
    for event in pending:
        await bus.publish(event)


async def commit_and_publish(session: AsyncSession) -> None:
    """Commit the current transaction and emit queued events only on success."""

    try:
        await session.commit()
    except Exception:
        clear_queued_events(session)
        raise
    await publish_queued_events(session)


async def transition(
    session: AsyncSession,
    filing: Filing,
    new_state: FilingState,
    *,
    message: str = "",
    company_name: str | None = None,
    data: dict | None = None,
) -> None:
    """Move a filing to a new state, record an audit row and queue an event."""

    previous = filing.state
    filing.state = new_state
    filing.last_state_change_at = dt.datetime.now(dt.UTC)
    if new_state in FilingState.terminal():
        filing.completed_at = filing.last_state_change_at
        filing.next_retry_at = None

    session.add(
        AuditRecord(
            entity_type="filing",
            entity_id=filing.id,
            action=f"state:{previous.value}->{new_state.value}",
            detail={"message": message, **(data or {})},
        )
    )
    queue_event(
        session,
        PipelineEvent(
            type="filing.state",
            filing_id=filing.id,
            company_id=filing.company_id,
            company=company_name,
            state=new_state.value,
            message=message or f"state changed to {new_state.value}",
            data={"previous": previous.value, **(data or {})},
        ),
    )
    logger.info(
        "filing %d state %s -> %s", filing.id, previous.value, new_state.value
    )
