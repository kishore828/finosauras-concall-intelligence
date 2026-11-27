"""HTTP client for exchange endpoints.

Behaviour required by both exchanges:
- browser-like headers (both exchanges sit behind bot protection);
- NSE additionally requires cookies primed from the main site;
- polite pacing via a token-style rate limiter (default 0.5 req/s per host)
  with jitter, retries with exponential backoff honouring ``Retry-After``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import time
from typing import Any

import httpx

from ..core.config import Settings, get_settings
from ..core.errors import ExchangeBlockedError, UpstreamUnavailableError
from ..core.logging import get_logger

logger = get_logger(__name__)

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
}

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class RateLimiter:
    """Simple per-host pacing with jitter (single-process scope)."""

    def __init__(self, rps: float, jitter: float = 0.2) -> None:
        self.min_interval = 1.0 / rps if rps > 0 else 0.0
        self.jitter = jitter
        self._last_request: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def acquire(self, host: str) -> None:
        if self.min_interval <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            last = self._last_request.get(host)
            wait = 0.0
            if last is not None:
                wait = max(0.0, self.min_interval - (now - last))
            wait += random.uniform(0, self.jitter)
            self._last_request[host] = now + wait
        if wait > 0:
            await asyncio.sleep(wait)


class ExchangeHttpClient:
    """Shared HTTP behaviour for NSE and BSE adapters."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        rate_limit_rps: float | None = None,
        cookie_prime_urls: list[str] | None = None,
        exchange_name: str = "exchange",
    ) -> None:
        self.settings = settings or get_settings()
        self.rate_limit_rps = (
            rate_limit_rps if rate_limit_rps is not None else self.settings.rate_limit_rps
        )
        self.limiter = RateLimiter(self.rate_limit_rps)
        self.cookie_prime_urls = cookie_prime_urls or []
        self.exchange_name = exchange_name
        self._client: httpx.AsyncClient | None = None
        self._cookies_primed = False

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                http2=True,
                follow_redirects=True,
                timeout=httpx.Timeout(self.settings.request_timeout_s, connect=15.0),
                headers=dict(BROWSER_HEADERS),
            )
        if not self._cookies_primed and self.cookie_prime_urls:
            await self._prime_cookies()
        return self._client

    async def _prime_cookies(self) -> None:
        assert self._client is not None
        self._cookies_primed = True
        for url in self.cookie_prime_urls:
            with contextlib.suppress(httpx.HTTPError):
                await self.limiter.acquire(httpx.URL(url).host)
                response = await self._client.get(url)
                logger.info(
                    "cookie priming %s -> %s (%d cookies)",
                    url,
                    response.status_code,
                    len(self._client.cookies.jar),
                )
                if response.status_code < 400:
                    break

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
            self._cookies_primed = False

    async def __aenter__(self) -> ExchangeHttpClient:
        await self._ensure_client()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def _request_with_retries(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        client = await self._ensure_client()
        host = httpx.URL(url).host
        attempt = 0
        last_error: Exception | None = None
        response: httpx.Response | None = None
        while True:
            await self.limiter.acquire(host)
            try:
                response = await client.request(
                    method, url, params=params, headers=headers
                )
            except httpx.TimeoutException as exc:
                last_error = exc
                response = None
            except httpx.HTTPError as exc:
                last_error = exc
                response = None
            else:
                if response.status_code == 403:
                    raise ExchangeBlockedError(
                        f"{self.exchange_name} refused the request (403) for {url}",
                        details={"host": host},
                    )
                if response.status_code not in RETRYABLE_STATUS:
                    return response

            attempt += 1
            if attempt > self.settings.max_http_retries:
                if response is not None:
                    raise UpstreamUnavailableError(
                        f"{self.exchange_name} returned {response.status_code} for {url}",
                        details={"status": response.status_code},
                    )
                raise UpstreamUnavailableError(
                    f"{self.exchange_name} request failed after retries: {last_error}",
                    details={"error": type(last_error).__name__ if last_error else "unknown"},
                )

            delay = min(30.0, 0.5 * (2 ** (attempt - 1)))
            retry_after = None if response is None else response.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = max(delay, float(retry_after))
            delay += random.uniform(0, 0.5)
            logger.warning(
                "%s request retry %d for %s in %.1fs",
                self.exchange_name,
                attempt,
                url,
                delay,
            )
            await asyncio.sleep(delay)

    async def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        response = await self._request_with_retries(
            "GET", url, params=params, headers=headers
        )
        try:
            return response.json()
        except json.JSONDecodeError as exc:
            raise UpstreamUnavailableError(
                f"{self.exchange_name} returned malformed JSON from {url}",
                details={"error": str(exc)},
            ) from exc

    async def get_stream(
        self, url: str, *, max_bytes: int, timeout_s: float | None = None
    ) -> bytes:
        """Stream a download with a hard size cap."""

        client = await self._ensure_client()
        if timeout_s is not None:
            client.timeout = httpx.Timeout(timeout_s, connect=15.0)
        buffer = bytearray()
        async with client.stream("GET", url) as response:
            if response.status_code == 403:
                raise ExchangeBlockedError(
                    f"{self.exchange_name} refused the download (403) for {url}"
                )
            response.raise_for_status()
            async for chunk in response.aiter_bytes(64 * 1024):
                buffer.extend(chunk)
                if len(buffer) > max_bytes:
                    raise UpstreamUnavailableError(
                        f"download from {url} exceeded the {max_bytes} byte limit"
                    )
        return bytes(buffer)
