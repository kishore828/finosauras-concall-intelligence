"""API response models (also drive the OpenAPI docs)."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CompanyOut(ApiModel):
    id: int
    name: str
    slug: str
    sector: str | None = None
    nse_symbol: str | None = None
    bse_code: str | None = None
    filings_count: int = 0
    latest_summary_id: int | None = None


class FilingOut(ApiModel):
    id: int
    company_id: int
    company_name: str | None = None
    state: str
    quarter: str | None = None
    call_date: dt.date | None = None
    source: str
    source_url: str | None = None
    discovered_at: dt.datetime | None = None
    completed_at: dt.datetime | None = None
    attempts: int = 0
    error_count: int = 0
    failure_reason: str | None = None
    needs_ocr: bool = False
    is_audio_only: bool = False
    duplicate_of_filing_id: int | None = None
    document_sha256: str | None = None
    has_summary: bool = False


class AnnouncementOut(ApiModel):
    id: int
    exchange: str
    external_id: str | None = None
    company_id: int | None = None
    headline: str
    subcategory: str | None = None
    posted_at: dt.datetime | None = None
    attachment_url: str | None = None
    is_transcript: bool = False
    is_audio_only: bool = False
    quarter_hint: str | None = None
    call_date: dt.date | None = None


class JobOut(ApiModel):
    id: int
    kind: str
    status: str
    filing_id: int | None = None
    attempts: int = 0
    run_after: dt.datetime | None = None
    started_at: dt.datetime | None = None
    finished_at: dt.datetime | None = None
    last_error: str | None = None


class IngestionRunOut(ApiModel):
    id: int
    exchange: str | None = None
    mode: str
    started_at: dt.datetime | None = None
    finished_at: dt.datetime | None = None
    status: str
    announcements_seen: int = 0
    transcripts_found: int = 0
    filings_created: int = 0
    duplicates: int = 0


class StatsOut(ApiModel):
    companies: int = 0
    filings_total: int = 0
    filings_by_state: dict[str, int] = Field(default_factory=dict)
    summaries_total: int = 0
    transcripts_total: int = 0
    announcements_total: int = 0
    documents_total: int = 0
    last_poll: IngestionRunOut | None = None
    worker_heartbeat: str | None = None


class PollResult(BaseModel):
    announcements_seen: int
    transcripts_found: int
    filings_created: int
    duplicates: int
    filings_dispatched: int
    errors: list[str] = Field(default_factory=list)


class Page(BaseModel):
    total: int
    limit: int
    offset: int
