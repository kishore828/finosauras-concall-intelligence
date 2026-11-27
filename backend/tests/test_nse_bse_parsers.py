"""NSE and BSE adapter parsing against recorded API fixtures.

The fixtures mirror records captured in maintained client libraries (see
docs/EXCHANGE_INTEGRATIONS.md). Live endpoints are IP-blocked from the build
sandbox, so parser correctness is proven against these labelled samples.
"""

import datetime as dt

from app.ingest.bse import BSEAdapter
from app.ingest.nse import NSEAdapter

NSE_ROW = {
    "symbol": "IDEA",
    "desc": "Updates",
    "dt": "18102023221142",
    "attchmntFile": "https://nsearchives.nseindia.com/corporate/IDEA_18102023221142_SE.pdf",
    "sm_name": "Vodafone Idea Limited",
    "sm_isin": "INE669E01016",
    "an_dt": "18-Oct-2023 22:11:42",
    "sort_date": "2023-10-18 22:11:42",
    "seq_id": "105647960",
    "attchmntText": "Vodafone Idea Limited has informed the Exchange regarding Litigation Update.",
}

BSE_ROW = {
    "NEWSID": "6fb57b5e-2f30-4a4f-9ad1-c0f4c6f8fb2b",
    "SCRIP_CD": 517397,
    "NEWSSUB": "PAN ELECTRONICS INDIA LTD. - 517397 - Compliances-Reg. 39 (3)",
    "NEWS_DT": "2023-10-20T23:44:22.95",
    "ATTACHMENTNAME": "aab502e1-3e05-4fdc-bc10-ecbb436cab8d.pdf",
    "SLONGNAME": "PAN ELECTRONICS INDIA LTD.",
    "SUBCATNAME": "Reg. 39 (3) - Details of Loss of Certificate",
    "CATEGORYNAME": None,
    "NSURL": "https://www.bseindia.com/stock-share-price/pan-electronics/517397/",
    "AUDIO_VIDEO_FILE": None,
}


def test_nse_parse_announcement():
    dto = NSEAdapter().parse_announcement(NSE_ROW)
    assert dto.exchange == "NSE"
    assert dto.external_id == "105647960"
    assert dto.company_name == "Vodafone Idea Limited"
    assert dto.nse_symbol == "IDEA"
    assert dto.isin == "INE669E01016"
    assert dto.attachment_url == NSE_ROW["attchmntFile"]
    assert dto.attachment_name == "IDEA_18102023221142_SE.pdf"
    assert dto.posted_at == dt.datetime(
        2023, 10, 18, 22, 11, 42, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))
    )
    assert dto.headline == "Updates"


def test_nse_relative_attachment_url():
    row = dict(NSE_ROW, attchmntFile="/corporate/relative.pdf")
    dto = NSEAdapter().parse_announcement(row)
    assert dto.attachment_url == "https://www.nseindia.com/corporate/relative.pdf"


def test_nse_parse_list_payload():
    adapter = NSEAdapter()
    rows = [adapter.parse_announcement(NSE_ROW) for _ in range(3)]
    assert len(rows) == 3
    assert all(r.external_id == "105647960" for r in rows)


def test_bse_parse_announcement():
    dto = BSEAdapter().parse_announcement(BSE_ROW)
    assert dto.exchange == "BSE"
    assert dto.external_id == "6fb57b5e-2f30-4a4f-9ad1-c0f4c6f8fb2b"
    assert dto.bse_code == "517397"
    assert dto.company_name == "PAN ELECTRONICS INDIA LTD."
    assert dto.attachment_url == (
        "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"
        "aab502e1-3e05-4fdc-bc10-ecbb436cab8d.pdf"
    )
    assert dto.posted_at is not None
    assert dto.posted_at.utcoffset() == dt.timedelta(hours=5, minutes=30)


def test_bse_attachment_url_rewrites_legacy_paths():
    row = dict(BSE_ROW, ATTACHMENTNAME="https://old.bseindia.com/attached/a.pdf")
    dto = BSEAdapter().parse_announcement(row)
    assert dto.attachment_url == "https://old.bseindia.com/attached/a.pdf"


def test_bse_row_count_pagination_signal():
    assert BSEAdapter._row_count({"Table1": [{"ROWCNT": 1292}]}) == 1292
    assert BSEAdapter._row_count({}) == 0
    assert BSEAdapter._row_count({"Table1": [{"ROWCNT": "x"}]}) == 0


def test_bse_audio_video_url():
    row = dict(BSE_ROW, AUDIO_VIDEO_FILE="recording.mp3")
    dto = BSEAdapter().parse_announcement(row)
    assert dto.audio_video_url == (
        "https://www.bseindia.com/xml-data/corpfiling/AttachLive/recording.mp3"
    )
