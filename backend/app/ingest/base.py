"""Shared adapter plumbing: announcement DTOs and the adapter interface."""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import ClassVar

from ..core.config import Settings
from .http import ExchangeHttpClient


@dataclass
class AnnouncementDTO:
    """Normalised announcement record, exchange-independent."""

    exchange: str
    external_id: str | None
    company_name: str | None
    headline: str
    nse_symbol: str | None = None
    bse_code: str | None = None
    isin: str | None = None
    description: str | None = None
    category: str | None = None
    subcategory: str | None = None
    posted_at: dt.datetime | None = None
    attachment_url: str | None = None
    attachment_name: str | None = None
    audio_video_url: str | None = None
    quarter_hint: str | None = None
    call_date: dt.date | None = None
    raw: dict = field(default_factory=dict)


class ExchangeAdapter(ABC):
    """Contract every exchange ingestion adapter implements."""

    name: ClassVar[str] = "exchange"

    def __init__(
        self,
        client: ExchangeHttpClient,
        settings: Settings | None = None,
    ) -> None:
        self.client = client
        self.settings = settings or client.settings

    @abstractmethod
    async def fetch_recent(
        self,
        *,
        nse_symbol: str | None = None,
        bse_code: str | None = None,
        since: dt.datetime,
        until: dt.datetime | None = None,
    ) -> list[AnnouncementDTO]:
        """Discover announcements for one company in a time window."""

    async def close(self) -> None:
        await self.client.close()
