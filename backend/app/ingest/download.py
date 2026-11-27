"""SSRF-safe PDF download with size limits, timeouts and content addressing."""

from __future__ import annotations

import contextlib
import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ..core.config import Settings, get_settings
from ..core.errors import DownloadError
from ..core.security import guard_download_url, sha256_hex
from .http import BROWSER_HEADERS, RateLimiter

MIN_PDF_BYTES = 512
MAX_REDIRECTS = 3
PDF_MAGIC = b"%PDF-"
_RETRYABLE_DOWNLOAD_STATUS = {429, 500, 502, 503, 504}


@dataclass
class DownloadResult:
    data: bytes
    sha256: str
    content_type: str | None
    final_url: str
    size_bytes: int
    filename: str | None


class DownloadService:
    """Downloads filing PDFs into content-addressed storage.

    Documents are stored under ``DATA_DIR/documents/<aa>/<bb>/<sha256>.pdf`` so
    identical files (e.g. the same transcript filed on both exchanges) are
    stored once and deduplicated by hash.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.limiter = RateLimiter(1.0)  # polite pacing for document hosts

    async def download(self, url: str) -> DownloadResult:
        settings = self.settings
        max_bytes = settings.max_download_mb * 1024 * 1024
        await guard_download_url(url, settings)

        timeout = httpx.Timeout(settings.download_timeout_s, connect=20.0)
        headers = dict(BROWSER_HEADERS)
        headers["Accept"] = "application/pdf,application/octet-stream,*/*"
        async with httpx.AsyncClient(
            http2=True,
            follow_redirects=False,
            timeout=timeout,
            headers=headers,
        ) as client:
            current_url = url
            for _ in range(MAX_REDIRECTS + 1):
                # Re-validate every hop: redirects are a common SSRF vector.
                await guard_download_url(current_url, settings)
                host = urlparse(current_url).hostname or ""
                req_headers: dict[str, str] = {}
                if host.endswith("bseindia.com"):
                    req_headers["Referer"] = "https://www.bseindia.com/"
                elif host.endswith("nseindia.com"):
                    req_headers["Referer"] = "https://www.nseindia.com/"
                await self.limiter.acquire(host)
                try:
                    response = await client.get(current_url, headers=req_headers)
                except httpx.TimeoutException as exc:
                    raise DownloadError(
                        f"timeout downloading {url}", retryable=True
                    ) from exc
                except httpx.HTTPError as exc:
                    raise DownloadError(
                        f"network error downloading {url}: {type(exc).__name__}",
                        retryable=True,
                    ) from exc

                if response.is_redirect:
                    location = response.headers.get("Location")
                    if not location:
                        raise DownloadError(f"redirect without Location from {current_url}")
                    current_url = str(response.next_request.url)  # type: ignore[union-attr]
                    continue
                if response.status_code == 404:
                    if "/xml-data/corpfiling/AttachLive/" in current_url:
                        current_url = current_url.replace(
                            "/xml-data/corpfiling/AttachLive/",
                            "/xml-data/corpfiling/AttachHis/",
                            1,
                        )
                        continue
                    raise DownloadError(f"document not found (404): {url}", retryable=False)
                if response.status_code in _RETRYABLE_DOWNLOAD_STATUS:
                    retry_after = response.headers.get("Retry-After")
                    ra = float(retry_after) if retry_after and retry_after.isdigit() else None
                    raise DownloadError(
                        f"upstream {response.status_code} downloading {url}",
                        retryable=True,
                        retry_after=ra,
                    )
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    raise DownloadError(
                        f"HTTP {response.status_code} downloading {url}",
                        retryable=False,
                    ) from exc
                data = response.content
                if len(data) > max_bytes:
                    raise DownloadError(
                        f"document exceeds the {settings.max_download_mb} MB limit",
                        retryable=False,
                    )
                break
            else:
                raise DownloadError(f"too many redirects downloading {url}", retryable=False)

        if len(data) < MIN_PDF_BYTES or not data.startswith(PDF_MAGIC):
            raise DownloadError(
                f"response from {url} is not a PDF (first bytes: {data[:16]!r})",
                retryable=False,
            )
        content_type = response.headers.get("content-type")
        filename = Path(urlparse(url).path).name or None
        return DownloadResult(
            data=data,
            sha256=sha256_hex(data),
            content_type=content_type,
            final_url=str(response.url),
            size_bytes=len(data),
            filename=filename,
        )

    def store(self, data: bytes) -> Path:
        digest = sha256_hex(data)
        target = (
            self.settings.documents_dir
            / digest[:2]
            / digest[2:4]
            / f"{digest}.pdf"
        )
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".part")
            tmp.write_bytes(data)
            with contextlib.suppress(OSError):
                tmp.replace(target)
        return target

    async def fetch_and_store(self, url: str) -> tuple[DownloadResult, Path]:
        result = await self.download(url)
        path = self.store(result.data)
        return result, path


def content_disposition_date() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y%m%d")
