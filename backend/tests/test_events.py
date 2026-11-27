"""Event bus behaviour."""

import asyncio

from app.pipeline.events import EventBus, PipelineEvent


async def test_publish_reaches_subscribers():
    bus = EventBus()
    queue = bus.subscribe()
    event = PipelineEvent(type="filing.state", filing_id=1, message="hello")
    await bus.publish(event)
    received = await asyncio.wait_for(queue.get(), timeout=2)
    assert received["type"] == "filing.state"
    assert received["message"] == "hello"
    assert received["filing_id"] == 1
    bus.unsubscribe(queue)


async def test_unsubscribe_stops_delivery():
    bus = EventBus()
    queue = bus.subscribe()
    bus.unsubscribe(queue)
    await bus.publish(PipelineEvent(type="filing.state", message="after"))
    assert queue.empty()


async def test_event_serialisation_roundtrip():
    import json

    event = PipelineEvent(
        type="summary.created", company="Wipro", data={"summary_id": 9}
    )
    payload = json.loads(event.to_json())
    assert payload["company"] == "Wipro"
    assert payload["data"]["summary_id"] == 9
    assert payload["event_id"]
