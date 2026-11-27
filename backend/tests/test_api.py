"""API endpoints against the real app (ASGI transport, SQLite)."""

import asyncio

import httpx
import pytest

from app.main import create_app


@pytest.fixture()
async def client(engine):
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_health_live(client):
    response = await client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


async def test_health_ready_checks(client):
    response = await client.get("/api/v1/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["checks"]["database"] is True


async def test_companies_empty(client):
    response = await client.get("/api/v1/companies")
    assert response.status_code == 200
    assert response.json()["page"]["total"] >= 0


async def test_companies_search(client):
    response = await client.get("/api/v1/companies?search=nonexistent-xyz")
    assert response.status_code == 200
    assert response.json()["page"]["total"] == 0


async def test_company_404_shape(client):
    response = await client.get("/api/v1/companies/9999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "http_error"


async def test_filings_404(client):
    response = await client.get("/api/v1/filings/99999")
    assert response.status_code == 404


async def test_documents_invalid_hash(client):
    response = await client.get("/api/v1/documents/zzzz")
    assert response.status_code in (400, 404)  # route registered; bad hash never 200
    assert response.json()["error"]["code"] in ("bad_request", "http_error")


async def test_validation_error_422(client):
    response = await client.post(
        "/api/v1/ingest/url",
        json={"url": "not-a-url", "company_name": "x"},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"


async def test_security_headers_present(client):
    response = await client.get("/api/v1/health/live")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"


async def test_openapi_and_docs(client):
    openapi = await client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    assert "/api/v1/filings" in paths
    assert "/api/v1/companies" in paths
    assert "/api/v1/summaries" in paths
    assert "/api/v1/announcements" in paths
    assert "/api/v1/jobs" in paths
    assert "/api/v1/stats" in paths
    assert "/api/v1/ingest/poll" in paths
    docs = await client.get("/docs")
    assert docs.status_code == 200


async def test_ingest_url_requires_valid_quarter(client):
    response = await client.post(
        "/api/v1/ingest/url",
        json={"url": "https://example.com/a.pdf", "company_name": "Test Ltd", "quarter": "Q9 FY99"},
    )
    assert response.status_code == 422


async def test_stats_shape(client):
    response = await client.get("/api/v1/stats")
    assert response.status_code == 200
    body = response.json()
    for key in (
        "companies", "filings_total", "filings_by_state", "summaries_total",
        "transcripts_total", "announcements_total", "documents_total",
    ):
        assert key in body


@pytest.fixture()
async def live_server():
    """Real uvicorn server on a random port (needed for SSE streaming)."""
    import threading

    import uvicorn

    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=8901, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    import httpx as _httpx

    for _ in range(50):
        try:
            await _httpx.AsyncClient().get("http://127.0.0.1:8901/api/v1/health/live")
            break
        except _httpx.HTTPError:
            await asyncio.sleep(0.2)
    yield "http://127.0.0.1:8901"
    server.should_exit = True
    thread.join(timeout=5)


async def test_events_sse_connects(live_server):
    import asyncio as _asyncio

    import httpx as _httpx

    async with _httpx.AsyncClient(timeout=10) as client:
        async def read_first() -> bool:
            async with client.stream("GET", f"{live_server}/api/v1/events/stream") as response:
                assert response.status_code == 200
                assert response.headers["content-type"].startswith("text/event-stream")
                async for chunk in response.aiter_text():
                    if "connected" in chunk:
                        return True
            return False

        got = await _asyncio.wait_for(read_first(), timeout=8)
        assert got is True
