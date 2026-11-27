"""NSE corporate-announcements adapter.

Endpoint (verified against recorded API samples in maintained client
libraries; live access is IP-blocked from this build sandbox - see
docs/EXCHANGE_INTEGRATIONS.md):

    GET https://www.nseindia.com/api/corporate-announcements
        ?index=equities&symbol=<SYMBOL>&from_date=%d-%m-%Y&to_date=%d-%m-%Y

NSE sits behind Akamai bot protection and requires cookies from the main
site before API calls succeed. The response is a JSON list of records; the
fields this adapter relies on are:

    symbol        "IDEA"                  -> NSE symbol
    sm_name       "Vodafone Idea Limited" -> company name
    sm_isin       "INE669E01016"          -> ISIN
    desc          "Updates"               -> headline / subject
    attchmntText  "Vodafone Idea Limited has informed the Exchange regarding..."
    attchmntFile  "https://nsearchives.nseindia.com/corporate/....pdf"
    seq_id        "105647960"             -> external id
    an_dt         "18-Oct-2023 22:11:42"  -> announcement timestamp
    sort_date     "2023-10-18 22:11:42"
"""

from __future__ import annotations

import datetime as dt

from ..core.logging import get_logger
from .base import AnnouncementDTO, ExchangeAdapter
from .http import ExchangeHttpClient

logger = get_logger(__name__)

NSE_BASE = "https://www.nseindia.com"
NSE_ANNOUNCEMENTS_URL = f"{NSE_BASE}/api/corporate-announcements"
NSE_COOKIE_PRIME_URLS = [
    "https://www.nseindia.com/option-chain",
    "https://www.nseindia.com",
]
NSE_DATE_FORMAT = "%d-%m-%Y"  # NSE API dates are dd-mm-YYYY
_AN_DT_FORMAT = "%d-%b-%Y %H:%M:%S"


class NSEAdapter(ExchangeAdapter):
    name = "NSE"

    def __init__(self, client: ExchangeHttpClient | None = None) -> None:
        super().__init__(
            client
            or ExchangeHttpClient(
                cookie_prime_urls=NSE_COOKIE_PRIME_URLS,
                exchange_name=self.name,
            ),
        )

    async def fetch_recent(
        self,
        *,
        nse_symbol: str | None = None,
        bse_code: str | None = None,
        since: dt.datetime,
        until: dt.datetime | None = None,
    ) -> list[AnnouncementDTO]:
        if not nse_symbol:
            return []
        until = until or dt.datetime.now()
        params = {
            "index": "equities",
            "symbol": nse_symbol,
            "from_date": since.strftime(NSE_DATE_FORMAT),
            "to_date": until.strftime(NSE_DATE_FORMAT),
        }
        payload = await self.client.get_json(NSE_ANNOUNCEMENTS_URL, params=params)
        if isinstance(payload, dict):
            rows = payload.get("data") or []
        elif isinstance(payload, list):
            rows = payload
        else:
            rows = []
        results: list[AnnouncementDTO] = []
        for row in rows:
            try:
                results.append(self.parse_announcement(row))
            except Exception:  # noqa: BLE001 - one malformed record must not kill a poll
                logger.exception("failed to parse NSE announcement row: %r", row)
        return results

    def parse_announcement(self, row: dict) -> AnnouncementDTO:
        attachment = (row.get("attchmntFile") or "").strip() or None
        if attachment and not attachment.lower().startswith(("http://", "https://")):
            attachment = f"{NSE_BASE}{attachment if attachment.startswith('/') else '/' + attachment}"

        posted = self._parse_posted(row)
        return AnnouncementDTO(
            exchange=self.name,
            external_id=str(row.get("seq_id")) if row.get("seq_id") is not None else None,
            company_name=(row.get("sm_name") or "").strip() or None,
            nse_symbol=(row.get("symbol") or "").strip() or None,
            isin=(row.get("sm_isin") or "").strip() or None,
            headline=(row.get("desc") or "").strip()
            or (row.get("attchmntText") or "").strip()
            or "(no subject)",
            description=(row.get("attchmntText") or "").strip() or None,
            category="Corporate Announcements",
            posted_at=posted,
            attachment_url=attachment,
            attachment_name=attachment.rsplit("/", 1)[-1] if attachment else None,
            raw=dict(row),
        )

    @staticmethod
    def _parse_posted(row: dict) -> dt.datetime | None:
        ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
        for key, fmt in (("an_dt", _AN_DT_FORMAT), ("sort_date", "%Y-%m-%d %H:%M:%S")):
            value = (row.get(key) or "").strip()
            if not value:
                continue
            try:
                parsed = dt.datetime.strptime(value, fmt)
            except ValueError:
                continue
            return parsed.replace(tzinfo=ist)
        return None
