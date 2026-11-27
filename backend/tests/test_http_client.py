"""HTTP client behaviour: retries, backoff, 403 handling (respx-mocked)."""

import httpx
import pytest
import respx

from app.core.config import Settings
from app.core.errors import ExchangeBlockedError, UpstreamUnavailableError
from app.ingest.http import ExchangeHttpClient


def make_client(retries: int = 2) -> ExchangeHttpClient:
    return ExchangeHttpClient(
        Settings(
            llm_provider="none",
            max_http_retries=retries,
            rate_limit_rps=50,  # fast tests
            request_timeout_s=5,
            environment="test",
        ),
    )


@respx.mock
async def test_retry_on_429_then_success():
    route = respx.get("https://example.com/api").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    client = make_client()
    try:
        data = await client.get_json("https://example.com/api")
        assert data == {"ok": True}
        assert route.call_count == 2
    finally:
        await client.close()


@respx.mock
async def test_retry_exhausted_raises():
    respx.get("https://example.com/api").mock(return_value=httpx.Response(503))
    client = make_client(retries=1)
    try:
        with pytest.raises(UpstreamUnavailableError):
            await client.get_json("https://example.com/api")
    finally:
        await client.close()


@respx.mock
async def test_403_raises_exchange_blocked():
    respx.get("https://example.com/api").mock(return_value=httpx.Response(403))
    client = make_client()
    try:
        with pytest.raises(ExchangeBlockedError):
            await client.get_json("https://example.com/api")
    finally:
        await client.close()


@respx.mock
async def test_malformed_json_raises():
    respx.get("https://example.com/api").mock(
        return_value=httpx.Response(200, text="<html>not json</html>")
    )
    client = make_client()
    try:
        with pytest.raises(UpstreamUnavailableError):
            await client.get_json("https://example.com/api")
    finally:
        await client.close()


@respx.mock
async def test_stream_download_size_cap():
    respx.get("https://example.com/file.bin").mock(
        return_value=httpx.Response(200, content=b"x" * (3 * 1024 * 1024))
    )
    client = make_client()
    try:
        with pytest.raises(UpstreamUnavailableError, match="byte limit"):
            await client.get_stream("https://example.com/file.bin", max_bytes=1024)
    finally:
        await client.close()
