"""SSRF guard + PDF download validation."""

import pytest

from app.core.config import Settings
from app.core.errors import DownloadError
from app.core.security import guard_download_url, is_global_ip
from app.ingest.download import DownloadService

PRIVATE_SETTINGS = Settings(llm_provider="none", environment="test", allow_private_hosts=False)


def test_is_global_ip():
    assert is_global_ip("8.8.8.8")
    assert not is_global_ip("127.0.0.1")
    assert not is_global_ip("10.0.0.5")
    assert not is_global_ip("169.254.1.1")
    assert not is_global_ip("::1")
    assert not is_global_ip("192.168.1.10")


async def test_guard_rejects_local_address(monkeypatch):
    async def fake_resolve(hostname):
        return ["127.0.0.1"]

    monkeypatch.setattr("app.core.security.resolve_hostname", fake_resolve)
    with pytest.raises(DownloadError, match="non-public"):
        await guard_download_url("https://internal.example.com/doc.pdf", PRIVATE_SETTINGS)


async def test_guard_rejects_non_public(monkeypatch):
    async def fake_resolve(hostname):
        return ["8.8.8.8", "10.0.0.1"]

    monkeypatch.setattr("app.core.security.resolve_hostname", fake_resolve)
    with pytest.raises(DownloadError, match="non-public"):
        await guard_download_url("https://mixed.example.com/doc.pdf", PRIVATE_SETTINGS)


async def test_guard_allows_public(monkeypatch):
    async def fake_resolve(hostname):
        return ["93.184.216.34"]

    monkeypatch.setattr("app.core.security.resolve_hostname", fake_resolve)
    await guard_download_url("https://example.com/doc.pdf", PRIVATE_SETTINGS)


async def test_guard_rejects_http_scheme():
    with pytest.raises(DownloadError, match="plain-http"):
        await guard_download_url("http://example.com/doc.pdf", PRIVATE_SETTINGS)


async def test_guard_rejects_credentials():
    with pytest.raises(DownloadError, match="credentials"):
        await guard_download_url(
            "https://user:pass@example.com/doc.pdf", PRIVATE_SETTINGS
        )


async def test_guard_host_allowlist(monkeypatch):
    async def fake_resolve(hostname):
        return ["93.184.216.34"]

    monkeypatch.setattr("app.core.security.resolve_hostname", fake_resolve)
    settings = Settings(
        llm_provider="none", environment="test", allowed_download_hosts="nseindia.com"
    )
    with pytest.raises(DownloadError, match="allowlist"):
        await guard_download_url("https://example.com/doc.pdf", settings)
    await guard_download_url(
        "https://www.nseindia.com/corporate/doc.pdf", settings
    )


async def test_download_rejects_non_pdf(monkeypatch):
    import httpx
    import respx

    async def fake_resolve(hostname):
        return ["93.184.216.34"]

    monkeypatch.setattr("app.core.security.resolve_hostname", fake_resolve)
    service = DownloadService(PRIVATE_SETTINGS)
    with respx.mock:
        respx.get("https://example.com/doc.pdf").mock(
            return_value=httpx.Response(200, content=b"<html>not a pdf</html>")
        )
        with pytest.raises(DownloadError, match="not a PDF"):
            await service.download("https://example.com/doc.pdf")


async def test_download_rejects_oversize(monkeypatch):
    import httpx
    import respx

    async def fake_resolve(hostname):
        return ["93.184.216.34"]

    monkeypatch.setattr("app.core.security.resolve_hostname", fake_resolve)
    settings = Settings(
        llm_provider="none", environment="test", max_download_mb=1
    )
    service = DownloadService(settings)
    payload = b"%PDF-1.4\n" + b"x" * (1024 * 1024 + 100)
    with respx.mock:
        respx.get("https://example.com/big.pdf").mock(
            return_value=httpx.Response(200, content=payload)
        )
        with pytest.raises(DownloadError, match="limit"):
            await service.download("https://example.com/big.pdf")
