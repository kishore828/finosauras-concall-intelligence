"""Security helpers: hashing, slugs and SSRF protection for downloads."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import re
import socket
import unicodedata
from urllib.parse import urlparse

from ..core.config import Settings
from ..core.errors import DownloadError
from ..core.logging import get_logger

logger = get_logger(__name__)

_SLUG_STRIP_RE = re.compile(r"[^a-z0-9]+")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slugify(name: str) -> str:
    """ASCII slug for URLs and content-addressed paths."""

    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    text = text.replace("&", " and ").lower()
    slug = _SLUG_STRIP_RE.sub("-", text).strip("-")
    return slug or "company"


def is_global_ip(ip: str) -> bool:
    """True only for genuinely routable public addresses."""

    address = ipaddress.ip_address(ip)
    return address.is_global and not address.is_multicast and not address.is_link_local


async def resolve_hostname(hostname: str) -> list[str]:
    loop = asyncio.get_running_loop()
    records = await loop.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    return [str(record[4][0]) for record in records]


async def guard_download_url(url: str, settings: Settings) -> None:
    """Validate a URL before any request is made (SSRF protection).

    - https only (http allowed only when private hosts are explicitly enabled);
    - optional strict host allowlist;
    - resolves DNS and rejects if ANY resolved address is not public, which
      covers DNS-rebinding style redirects to internal services;
    - rejects embedded credentials.

    Residual risk: classic DNS-rebinding between check and fetch. Mitigated by
    the fact that the checker resolves at request time and the client is
    pointed at the same hostname; see docs/LIMITATIONS.md.
    """

    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http"):
        raise DownloadError(f"unsupported URL scheme: {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise DownloadError("URLs with embedded credentials are rejected")
    if parsed.scheme == "http" and not settings.allow_private_hosts:
        raise DownloadError("plain-http downloads are disabled (SSRF protection)")

    hostname = parsed.hostname or ""
    if not hostname:
        raise DownloadError("URL has no host")

    allowlist = settings.allowed_download_host_list
    if allowlist:
        host_lower = hostname.lower()
        if not any(host_lower == h or host_lower.endswith("." + h) for h in allowlist):
            raise DownloadError(f"host {hostname} is not in the download allowlist")

    if settings.allow_private_hosts:
        return  # dev/test convenience only

    try:
        ips = await resolve_hostname(hostname)
    except OSError as exc:
        raise DownloadError(f"cannot resolve host {hostname}: {type(exc).__name__}") from exc
    if not ips:
        raise DownloadError(f"host {hostname} resolved to no addresses")
    for address in ips:
        if not is_global_ip(address):
            raise DownloadError(
                f"host {hostname} resolves to a non-public address ({address}); refused"
            )
