"""Database schema.

Entities cover the full pipeline: companies and their exchange identifiers,
raw announcements, filings (the processing state machine), content-addressed
PDF documents, extracted transcripts, AI summaries, background jobs, processing
errors, audit records and ingestion runs.

Duplicate handling:
- announcements are unique per (exchange, external id) via ``dedup_key``;
- documents are content-addressed by SHA-256, so the same PDF filed on both
  exchanges maps to a single ``documents`` row;
- filings carry ``duplicate_of_filing_id`` for cross-exchange duplicates.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

JSONVariant = JSON().with_variant(JSONB(), "postgresql")


def _enum(enum_cls: type[StrEnum], length: int = 32) -> SAEnum:
    """Portable enum storage: VARCHAR + CHECK constraint on every backend."""

    return SAEnum(
        enum_cls,
        native_enum=False,
        length=length,
        values_callable=lambda cls: [member.value for member in cls],
        validate_strings=True,
    )


class Exchange(StrEnum):
    NSE = "NSE"
    BSE = "BSE"
    MANUAL = "MANUAL"  # ingest-api / CLI sourced URLs


class FilingSource(StrEnum):
    NSE = "NSE"
    BSE = "BSE"
    MANUAL = "manual"
    BACKFILL = "backfill"


class IdentifierKind(StrEnum):
    NSE_SYMBOL = "nse_symbol"
    BSE_CODE = "bse_code"
    ISIN = "isin"


class FilingState(StrEnum):
    DISCOVERED = "discovered"
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    VERIFYING = "verifying"
    EXTRACTING = "extracting"
    SUMMARIZING = "summarizing"
    VALIDATING = "validating"
    SUMMARIZED = "summarized"
    DUPLICATE = "duplicate"
    NOT_A_TRANSCRIPT = "not_a_transcript"
    AUDIO_ONLY = "audio_only"
    AWAITING_TRANSCRIPT = "awaiting_transcript"
    NEEDS_OCR = "needs_ocr"
    RETRY_WAIT = "retry_wait"
    DOWNLOAD_FAILED = "download_failed"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"

    @classmethod
    def terminal(cls) -> set[FilingState]:
        return {
            cls.SUMMARIZED,
            cls.DUPLICATE,
            cls.NOT_A_TRANSCRIPT,
            cls.AUDIO_ONLY,
            cls.AWAITING_TRANSCRIPT,
            cls.DOWNLOAD_FAILED,
            cls.UNAVAILABLE,
            cls.FAILED,
        }

    @classmethod
    def transient(cls) -> set[FilingState]:
        return {
            cls.DISCOVERED,
            cls.QUEUED,
            cls.DOWNLOADING,
            cls.VERIFYING,
            cls.EXTRACTING,
            cls.SUMMARIZING,
            cls.VALIDATING,
            cls.RETRY_WAIT,
        }

    @classmethod
    def retryable(cls) -> set[FilingState]:
        return {
            cls.RETRY_WAIT,
            cls.NEEDS_OCR,
        }

    @property
    def is_failure(self) -> bool:
        return self in {
            FilingState.DOWNLOAD_FAILED,
            FilingState.UNAVAILABLE,
            FilingState.FAILED,
        }


class DocumentRole(StrEnum):
    ORIGINAL = "original"
    OCR = "ocr"


class ExtractionMode(StrEnum):
    PYMUPDF = "pymupdf"
    OCR = "ocr"
    HYBRID = "hybrid"


class JobKind(StrEnum):
    POLL_EXCHANGES = "poll_exchanges"
    PROCESS_FILING = "process_filing"
    DISPATCH_DUE = "dispatch_due"
    HEARTBEAT = "heartbeat"
    BACKFILL = "backfill"


class JobStatus(StrEnum):
    QUEUED = "queued"
    STARTED = "started"
    SUCCESS = "success"
    FAILURE = "failure"
    RETRY = "retry"


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(220), nullable=False, unique=True)
    sector: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    identifiers: Mapped[list[ExchangeIdentifier]] = relationship(
        back_populates="company",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    filings: Mapped[list[Filing]] = relationship(back_populates="company")

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"<Company {self.slug}>"


class ExchangeIdentifier(Base):
    __tablename__ = "exchange_identifiers"
    __table_args__ = (
        UniqueConstraint("exchange", "kind", "value", name="uq_exchange_identifier_value"),
        Index("ix_exchange_identifiers_company", "company_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    exchange: Mapped[Exchange] = mapped_column(_enum(Exchange), nullable=False)
    kind: Mapped[IdentifierKind] = mapped_column(_enum(IdentifierKind), nullable=False)
    value: Mapped[str] = mapped_column(String(64), nullable=False)

    company: Mapped[Company] = relationship(back_populates="identifiers")


class Announcement(Base):
    __tablename__ = "announcements"
    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_announcements_dedup_key"),
        Index("ix_announcements_exchange_posted", "exchange", "posted_at"),
        Index("ix_announcements_is_transcript", "is_transcript"),
        Index("ix_announcements_company", "company_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exchange: Mapped[Exchange] = mapped_column(_enum(Exchange), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(80))
    dedup_key: Mapped[str] = mapped_column(String(80), nullable=False)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL")
    )
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(160))
    subcategory: Mapped[str | None] = mapped_column(String(200))
    posted_at: Mapped[dt.datetime | None] = mapped_column()
    attachment_name: Mapped[str | None] = mapped_column(String(300))
    attachment_url: Mapped[str | None] = mapped_column(Text)
    is_transcript: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_audio_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    audio_video_url: Mapped[str | None] = mapped_column(Text)
    quarter_hint: Mapped[str | None] = mapped_column(String(24))
    call_date: Mapped[dt.date | None] = mapped_column()
    raw: Mapped[dict | None] = mapped_column(JSONVariant)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Filing(Base):
    """One transcript document moving through the processing pipeline."""

    __tablename__ = "filings"
    __table_args__ = (
        Index("ix_filings_state", "state"),
        Index("ix_filings_company_quarter", "company_id", "quarter"),
        Index("ix_filings_state_changed", "state", "last_state_change_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), nullable=False)
    announcement_id: Mapped[int | None] = mapped_column(
        ForeignKey("announcements.id", ondelete="SET NULL"), unique=True
    )
    source: Mapped[FilingSource] = mapped_column(_enum(FilingSource), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    state: Mapped[FilingState] = mapped_column(
        _enum(FilingState), default=FilingState.DISCOVERED, nullable=False
    )
    quarter: Mapped[str | None] = mapped_column(String(24))
    call_date: Mapped[dt.date | None] = mapped_column()
    discovered_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[dt.datetime | None] = mapped_column()
    completed_at: Mapped[dt.datetime | None] = mapped_column()
    last_state_change_at: Mapped[dt.datetime | None] = mapped_column()
    next_retry_at: Mapped[dt.datetime | None] = mapped_column()
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    duplicate_of_filing_id: Mapped[int | None] = mapped_column(
        ForeignKey("filings.id", ondelete="SET NULL")
    )
    supersedes_filing_id: Mapped[int | None] = mapped_column(
        ForeignKey("filings.id", ondelete="SET NULL")
    )
    is_audio_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    needs_ocr: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    company: Mapped[Company] = relationship(back_populates="filings")
    announcement: Mapped[Announcement | None] = relationship()
    documents: Mapped[list[Document]] = relationship(
        secondary="filing_documents", lazy="selectin"
    )
    transcript: Mapped[Transcript | None] = relationship(
        back_populates="filing", uselist=False, lazy="selectin"
    )
    summaries: Mapped[list[Summary]] = relationship(
        back_populates="filing", cascade="all, delete-orphan", lazy="selectin"
    )


class Document(Base):
    """Content-addressed original PDF; identical bytes are stored once."""

    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("sha256", name="uq_documents_sha256"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(100))
    path: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(300))
    pages: Mapped[int | None] = mapped_column(Integer)
    first_seen_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    filings: Mapped[list[Filing]] = relationship(
        secondary="filing_documents", viewonly=True
    )


filing_documents = Table(
    "filing_documents",
    Base.metadata,
    Column("filing_id", Integer, ForeignKey("filings.id", ondelete="CASCADE"), primary_key=True),
    Column("document_id", Integer, ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True),
    Column("role", _enum(DocumentRole), default=DocumentRole.ORIGINAL, nullable=False),
)


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filing_id: Mapped[int] = mapped_column(
        ForeignKey("filings.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL")
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    cleaned_text: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_text_hash: Mapped[str | None] = mapped_column(String(64))
    page_texts: Mapped[list | None] = mapped_column(JSONVariant)
    n_pages: Mapped[int | None] = mapped_column(Integer)
    extraction_mode: Mapped[ExtractionMode] = mapped_column(
        _enum(ExtractionMode), default=ExtractionMode.PYMUPDF, nullable=False
    )
    needs_ocr: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ocr_lang: Mapped[str | None] = mapped_column(String(16))
    speaker_count: Mapped[int | None] = mapped_column(Integer)
    word_count: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    filing: Mapped[Filing] = relationship(back_populates="transcript", lazy="selectin")


class Summary(Base):
    __tablename__ = "summaries"
    __table_args__ = (
        Index("ix_summaries_filing_latest", "filing_id", "is_latest"),
        Index("ix_summaries_company_latest", "company_id", "is_latest"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filing_id: Mapped[int] = mapped_column(ForeignKey("filings.id", ondelete="CASCADE"), nullable=False)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), nullable=False)
    quarter: Mapped[str | None] = mapped_column(String(24))
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    markdown: Mapped[str | None] = mapped_column(Text)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    provider: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    grounding: Mapped[dict | None] = mapped_column(JSONVariant)
    sentiment: Mapped[dict | None] = mapped_column(JSONVariant)
    usage: Mapped[dict | None] = mapped_column(JSONVariant)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    filing: Mapped[Filing] = relationship(back_populates="summaries", lazy="selectin")


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_run_after", "status", "run_after"),
        Index("ix_jobs_celery_id", "celery_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[JobKind] = mapped_column(_enum(JobKind), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        _enum(JobStatus), default=JobStatus.QUEUED, nullable=False
    )
    celery_id: Mapped[str | None] = mapped_column(String(64))
    filing_id: Mapped[int | None] = mapped_column(
        ForeignKey("filings.id", ondelete="CASCADE")
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    run_after: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[dt.datetime | None] = mapped_column()
    finished_at: Mapped[dt.datetime | None] = mapped_column()
    last_error: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSONVariant)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class ProcessingError(Base):
    __tablename__ = "processing_errors"
    __table_args__ = (Index("ix_processing_errors_filing", "filing_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filing_id: Mapped[int | None] = mapped_column(
        ForeignKey("filings.id", ondelete="CASCADE")
    )
    stage: Mapped[str] = mapped_column(String(40), nullable=False)
    error_type: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSONVariant)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class AuditRecord(Base):
    __tablename__ = "audit_records"
    __table_args__ = (Index("ix_audit_records_entity", "entity_type", "entity_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    actor: Mapped[str] = mapped_column(String(40), default="system", nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSONVariant)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exchange: Mapped[Exchange | None] = mapped_column(_enum(Exchange))
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="poll")
    started_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[dt.datetime | None] = mapped_column()
    status: Mapped[str] = mapped_column(String(20), default="running", nullable=False)
    announcements_seen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    transcripts_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    filings_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSONVariant)
