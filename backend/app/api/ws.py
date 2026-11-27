"""Real-time updates: canonical WebSocket feed (/ws/events) and SSE (/api/v1/events/stream).

Both read from the shared event bus, which aggregates in-process publishes and
Redis pub/sub messages from the worker.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hmac
import json

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse

from ..core.config import get_settings
from ..pipeline.events import bus
from ..schemas.summary import SUMMARY_SCHEMA_VERSION

ws_router = APIRouter(tags=["events"])
sse_router = APIRouter(tags=["events"])

WS_KEEPALIVE_S = 15.0


def _ws_authorized(websocket: WebSocket) -> bool:
    settings = get_settings()
    if not settings.ws_require_auth or not settings.api_token:
        return True
    token = websocket.query_params.get("token")
    if not token:
        auth = websocket.headers.get("authorization") or ""
        if auth.startswith("Bearer "):
            token = auth.removeprefix("Bearer ").strip()
    if not token:
        return False
    return hmac.compare_digest(token, settings.api_token)


@ws_router.websocket("/ws/events")
async def events_websocket(websocket: WebSocket) -> None:
    if not _ws_authorized(websocket):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    queue = bus.subscribe()
    try:
        await websocket.send_json(
            {
                "type": "connected",
                "schema_version": SUMMARY_SCHEMA_VERSION,
                "ts": dt.datetime.now(dt.UTC).isoformat(),
            }
        )
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=WS_KEEPALIVE_S)
                await websocket.send_json(message)
            except TimeoutError:
                await websocket.send_json(
                    {
                        "type": "keepalive",
                        "ts": dt.datetime.now(dt.UTC).isoformat(),
                    }
                )
    except WebSocketDisconnect:
        return
    except Exception:  # noqa: BLE001 - client vanished mid-send
        return
    finally:
        bus.unsubscribe(queue)


@sse_router.get("/events/stream")
async def events_sse(request: Request) -> StreamingResponse:
    queue = bus.subscribe()

    async def generator():  # type: ignore[no-untyped-def]
        try:
            yield (
                "data: "
                + json.dumps(
                    {
                        "type": "connected",
                        "schema_version": SUMMARY_SCHEMA_VERSION,
                        "ts": dt.datetime.now(dt.UTC).isoformat(),
                    }
                )
                + "\n\n"
            )
            while True:
                if await request.is_disconnected():
                    return
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=WS_KEEPALIVE_S)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(message, ensure_ascii=False)}\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
