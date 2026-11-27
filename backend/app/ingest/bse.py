"""BSE announcements adapter.

Endpoint (verified against recorded API samples in maintained client
libraries; live access is IP-blocked from this build sandbox - see
docs/EXCHANGE_INTEGRATIONS.md):

    GET https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w
        ?pageno=1&strCat=-1&subcategory=-1
        &strPrevDate=YYYYMMDD&strToDate=YYYYMMDD
        &strSearch=P&strScrip=<scrip code>&strType=C

BSE requires an Origin/Referer from www.bseindia.com. The response shape is:

    {"Table": [ ...announcement rows... ],
     "Table1": [{"ROWCNT": 1292}]}

Announcement rows carry the fields this adapter relies on:

    NEWSID         uuid                       -> external id
    SCRIP_CD       517397                     -> BSE scrip code
    SLONGNAME      "PAN ELECTRONICS INDIA LTD."
    NEWSSUB        "PAN ELECTRONICS INDIA LTD. - 517397 - Compliances-Reg. 39 (3)..."
    SUBCATNAME     "Announcement under Regulation 30 (LODR)-Earnings Call Transcript"
    NEWS_DT        "2023-10-20T23:44:22.95"
    ATTACHMENTNAME "aab502e1-....pdf"         -> attachment file name
    AUDIO_VIDEO_FILE                          -> audio/recording attachment (bonus)

The public attachment host is
    https://www.bseindia.com/xml-data/corpfiling/AttachLive/<ATTACHMENTNAME>
(older integrations used bseindia.com attachments subdomains that no longer
resolve; bare file names are always rewritten onto the current host).
"""

from __future__ import annotations

import datetime as dt

from ..core.logging import get_logger
from .base import AnnouncementDTO, ExchangeAdapter
from .http import ExchangeHttpClient

logger = get_logger(__name__)

BSE_BASE = "https://www.bseindia.com"
BSE_API_BASE = "https://api.bseindia.com"
BSE_API_URL = f"{BSE_API_BASE}/BseIndiaAPI/api/AnnSubCategoryGetData/w"
BSE_ATTACHMENT_URL = f"{BSE_BASE}/xml-data/corpfiling/AttachLive/"
BSE_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Origin": BSE_BASE,
    "Referer": f"{BSE_BASE}/",
}
MAX_PAGES = 10


class BSEAdapter(ExchangeAdapter):
    name = "BSE"

    def __init__(self, client: ExchangeHttpClient | None = None) -> None:
        super().__init__(client or ExchangeHttpClient(exchange_name=self.name))
        # per-request headers are merged by httpx on top of browser headers
        self._extra_headers = dict(BSE_HEADERS)

    async def fetch_recent(
        self,
        *,
        nse_symbol: str | None = None,
        bse_code: str | None = None,
        since: dt.datetime,
        until: dt.datetime | None = None,
    ) -> list[AnnouncementDTO]:
        if not bse_code:
            return []
        until = until or dt.datetime.now()
        date_from = since.strftime("%Y%m%d")
        date_to = until.strftime("%Y%m%d")

        results: list[AnnouncementDTO] = []
        fetched = 0
        for page in range(1, MAX_PAGES + 1):
            params = {
                "pageno": page,
                "strCat": -1,
                "subcategory": -1,
                "strPrevDate": date_from,
                "strToDate": date_to,
                "strSearch": "P",
                "strScrip": bse_code,
                "strType": "C",
            }
            payload = await self.client.get_json(
                BSE_API_URL, params=params, headers=self._extra_headers
            )
            if not isinstance(payload, dict):
                break
            rows = payload.get("Table") or []
            for row in rows:
                try:
                    results.append(self.parse_announcement(row))
                except Exception:  # noqa: BLE001
                    logger.exception("failed to parse BSE announcement row: %r", row)
            fetched += len(rows)
            total = self._row_count(payload)
            if not rows or fetched >= total:
                break
        return results

    @staticmethod
    def _row_count(payload: dict) -> int:
        table1 = payload.get("Table1") or []
        for item in table1:
            if isinstance(item, dict) and item.get("ROWCNT") is not None:
                try:
                    return int(item["ROWCNT"])
                except (TypeError, ValueError):
                    continue
        return 0

    def parse_announcement(self, row: dict) -> AnnouncementDTO:
        headline = (row.get("NEWSSUB") or row.get("HEADLINE") or "").strip() or "(no subject)"
        attachment = self._attachment_url(row)
        audio = (row.get("AUDIO_VIDEO_FILE") or "").strip() or None
        if audio and not audio.lower().startswith(("http://", "https://")):
            audio = f"{BSE_ATTACHMENT_URL}{audio}"
        return AnnouncementDTO(
            exchange=self.name,
            external_id=str(row.get("NEWSID")) if row.get("NEWSID") else None,
            company_name=(row.get("SLONGNAME") or "").strip() or None,
            bse_code=str(row.get("SCRIP_CD")) if row.get("SCRIP_CD") is not None else None,
            headline=headline,
            description=(row.get("HEADLINE") or row.get("MORE") or "").strip() or None,
            category=(row.get("CATEGORYNAME") or row.get("NEWSSUBCATEGORY") or "").strip()
            or None,
            subcategory=(row.get("SUBCATNAME") or "").strip() or None,
            posted_at=self._parse_posted(row),
            attachment_url=attachment,
            attachment_name=(row.get("ATTACHMENTNAME") or "").strip() or None,
            audio_video_url=audio,
            raw=dict(row),
        )

    @staticmethod
    def _attachment_url(row: dict) -> str | None:
        attachment = (row.get("ATTACHMENTNAME") or "").strip()
        if not attachment:
            return None
        if attachment.lower().startswith(("http://", "https://")):
            return attachment
        if "/" in attachment:
            # legacy rows may embed a path; keep only the file name
            attachment = attachment.rsplit("/", 1)[-1]
        return f"{BSE_ATTACHMENT_URL}{attachment}"

    @staticmethod
    def _parse_posted(row: dict) -> dt.datetime | None:
        for key in ("NEWS_DT", "DissemDT", "News_submission_dt"):
            value = (row.get(key) or "").strip()
            if not value:
                continue
            try:
                parsed = dt.datetime.fromisoformat(value)
            except ValueError:
                continue
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
            return parsed
        return None
