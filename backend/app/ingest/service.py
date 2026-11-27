"""Real-time ingestion orchestration.

``run_poll`` drives the exchange adapters through the watchlist: every
announcement is classified, stored (deduplicated per exchange+external id)
and, when it is a transcript, attached to a filing that enters the pipeline.
Deduplication layers (Phase 5):
1. Exchange announcement identity: (exchange, external_id) via ``dedup_key``.
2. Source attachment identity: identical attachment URL for the same company.
3. Cross-exchange pre-dedup: different exchange for same (company, quarter)
   with compatible call_date and no revision marker.
4. Exact binary document identity: SHA-256 content-addressed storage in runner.
5. Normalized transcript text identity: SHA-256 of cleaned text in runner.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..core.config import Settings
from ..core.errors import AppError, ExchangeBlockedError, UpstreamUnavailableError
from ..core.logging import get_logger
from ..core.security import sha256_hex
from ..db.models import (
    Announcement,
    AuditRecord,
    Company,
    Document,
    DocumentRole,
    Exchange,
    ExchangeIdentifier,
    Filing,
    FilingSource,
    FilingState,
    IdentifierKind,
    IngestionRun,
    Summary,
    Transcript,
    filing_documents,
)
from ..pipeline.states import commit_and_publish, transition
from .base import AnnouncementDTO
from .bse import BSEAdapter
from .classify import classify_announcement
from .metadata import parse_call_date, parse_quarter_label
from .nse import NSEAdapter
from .watchlist import Watchlist, WatchlistCompany

logger = get_logger(__name__)

_REVISION_RE = re.compile(
    r"\b(revised|corrigendum|rectified|amended|updated\s+transcript)\b", re.IGNORECASE
)


@dataclass
class PollStats:
    announcements_seen: int = 0
    transcripts_found: int = 0
    filings_created: int = 0
    duplicates: int = 0
    errors: list[str] = field(default_factory=list)
    filings: list[int] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "announcements_seen": self.announcements_seen,
            "transcripts_found": self.transcripts_found,
            "filings_created": self.filings_created,
            "duplicates": self.duplicates,
            "errors": self.errors,
        }


def _dedup_key(dto: AnnouncementDTO) -> str:
    if dto.external_id:
        return f"{dto.exchange}:{dto.external_id}"[:80]
    digest = sha256_hex((dto.attachment_url or dto.headline).encode())
    return f"{dto.exchange}:url:{digest[:40]}"


async def ensure_company(session: AsyncSession, watch_company: WatchlistCompany) -> Company:
    slug = watch_company.slug
    result = await session.execute(select(Company).where(Company.slug == slug))
    company = result.scalar_one_or_none()
    if company is None:
        company = Company(name=watch_company.name, slug=slug, sector=watch_company.sector)
        session.add(company)
        await session.flush()
    expected = [
        (Exchange.NSE, IdentifierKind.NSE_SYMBOL, watch_company.nse_symbol),
        (Exchange.BSE, IdentifierKind.BSE_CODE, watch_company.bse_code),
        (Exchange.NSE, IdentifierKind.ISIN, watch_company.isin),
    ]
    for exchange, kind, value in expected:
        if not value:
            continue
        found = await session.execute(
            select(ExchangeIdentifier).where(
                ExchangeIdentifier.company_id == company.id,
                ExchangeIdentifier.exchange == exchange,
                ExchangeIdentifier.kind == kind,
                ExchangeIdentifier.value == value,
            )
        )
        if found.scalar_one_or_none() is None:
            session.add(
                ExchangeIdentifier(
                    company_id=company.id, exchange=exchange, kind=kind, value=value
                )
            )
    await session.flush()
    return company


async def upsert_announcement(
    session: AsyncSession, dto: AnnouncementDTO, company: Company | None
) -> tuple[Announcement, bool]:
    key = _dedup_key(dto)
    result = await session.execute(
        select(Announcement).where(Announcement.dedup_key == key)
    )
    announcement = result.scalar_one_or_none()
    if announcement is not None:
        return announcement, False
    announcement = Announcement(
        exchange=Exchange(dto.exchange),
        external_id=dto.external_id,
        dedup_key=key,
        company_id=company.id if company else None,
        headline=dto.headline,
        description=dto.description,
        category=dto.category,
        subcategory=dto.subcategory,
        posted_at=dto.posted_at,
        attachment_url=dto.attachment_url,
        attachment_name=dto.attachment_name,
        is_transcript=False,
        is_audio_only=False,
        audio_video_url=dto.audio_video_url,
        raw=dto.raw,
    )
    session.add(announcement)
    await session.flush()
    return announcement, True


async def create_filing(
    session: AsyncSession,
    *,
    announcement: Announcement,
    company: Company,
    dto: AnnouncementDTO,
    source: FilingSource,
    classification=None,  # noqa: ANN001
) -> tuple[Filing, bool]:
    """Create the pipeline filing unless this exact transcript is already covered."""

    existing = await session.execute(
        select(Filing).where(Filing.announcement_id == announcement.id)
    )
    prior_for_announcement = existing.scalar_one_or_none()
    if prior_for_announcement is not None:
        return prior_for_announcement, False

    quarter = (
        dto.quarter_hint
        or (classification.quarter_hint if classification else None)
        or parse_quarter_label(f"{dto.headline} {dto.description or ''}")
    )
    call_date = dto.call_date or parse_call_date(
        f"{dto.headline} {dto.description or ''}",
        fallback_dates=False,
    )
    is_revision = bool(_REVISION_RE.search(f"{dto.headline} {dto.description or ''}"))

    # Source-attachment URL dedup for the same company.
    if dto.attachment_url and not is_revision:
        same_url = (
            await session.execute(
                select(Filing).where(
                    Filing.company_id == company.id,
                    Filing.source_url == dto.attachment_url,
                    Filing.state.notin_(
                        [FilingState.FAILED, FilingState.DOWNLOAD_FAILED, FilingState.UNAVAILABLE]
                    ),
                )
            )
        ).scalars().first()
        if same_url is not None:
            filing = Filing(
                company_id=company.id,
                announcement_id=announcement.id,
                source=source,
                source_url=dto.attachment_url,
                state=FilingState.DUPLICATE,
                quarter=quarter,
                call_date=call_date,
                duplicate_of_filing_id=same_url.id,
                is_audio_only=bool(dto.audio_video_url and not dto.attachment_url),
            )
            session.add(filing)
            await session.flush()
            return filing, True

    # Conservative cross-exchange pre-dedup: only across DIFFERENT exchanges for
    # the same (company, quarter) when call_date does not conflict and it is not
    # a revised/corrected transcript. Different calls or revisions proceed to
    # content-hash / text-hash checks.
    if quarter and not is_revision:
        candidates = (
            await session.execute(
                select(Filing).where(
                    Filing.company_id == company.id,
                    Filing.quarter == quarter,
                    Filing.source != source,
                    Filing.state.notin_(
                        [
                            FilingState.FAILED,
                            FilingState.DOWNLOAD_FAILED,
                            FilingState.UNAVAILABLE,
                            FilingState.NOT_A_TRANSCRIPT,
                        ]
                    ),
                )
            )
        ).scalars().all()
        for prior_filing in candidates:
            if (
                call_date is not None
                and prior_filing.call_date is not None
                and call_date != prior_filing.call_date
            ):
                continue
            filing = Filing(
                company_id=company.id,
                announcement_id=announcement.id,
                source=source,
                source_url=dto.attachment_url,
                state=FilingState.DUPLICATE,
                quarter=quarter,
                call_date=call_date,
                duplicate_of_filing_id=prior_filing.id,
                is_audio_only=bool(dto.audio_video_url and not dto.attachment_url),
            )
            session.add(filing)
            await session.flush()
            return filing, True

    filing = Filing(
        company_id=company.id,
        announcement_id=announcement.id,
        source=source,
        source_url=dto.attachment_url,
        state=FilingState.DISCOVERED,
        quarter=quarter,
        call_date=call_date,
        is_audio_only=bool(dto.audio_video_url and not dto.attachment_url),
    )
    session.add(filing)
    await session.flush()
    return filing, True


async def run_poll(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    watchlist: Watchlist,
    *,
    exchanges: tuple[str, ...] = ("NSE", "BSE"),
    since: dt.datetime | None = None,
    mode: str = "poll",
) -> PollStats:
    """Poll every watchlist company on every exchange; returns statistics."""

    stats = PollStats()
    now = dt.datetime.now(dt.UTC)
    if since is None:
        lookback = dt.timedelta(hours=settings.poll_lookback_hours)
        if mode == "backfill":
            lookback = dt.timedelta(days=settings.backfill_days)
        since = now - lookback

    run_row = IngestionRun(mode=mode, status="running")
    async with session_factory() as session:
        session.add(run_row)
        await session.commit()

    adapters = {"NSE": NSEAdapter, "BSE": BSEAdapter}
    for exchange in exchanges:
        adapter_cls = adapters.get(exchange)
        if adapter_cls is None:
            stats.errors.append(f"unknown exchange {exchange}")
            continue
        adapter = adapter_cls()
        try:
            for watch_company in watchlist.companies:
                try:
                    dtos = await adapter.fetch_recent(
                        nse_symbol=watch_company.nse_symbol,
                        bse_code=watch_company.bse_code,
                        since=since,
                        until=now,
                    )
                except ExchangeBlockedError as exc:
                    stats.errors.append(f"{exchange}: blocked ({exc.message})")
                    break
                except UpstreamUnavailableError as exc:
                    stats.errors.append(f"{exchange}: {exc.message}")
                    break
                stats.announcements_seen += len(dtos)

                async with session_factory() as session:
                    company = await ensure_company(session, watch_company)
                    for dto in dtos:
                        classification = classify_announcement(
                            dto.headline, dto.description, dto.subcategory
                        )
                        if not classification.actionable:
                            continue
                        if dto.call_date is None and dto.quarter_hint is None:
                            dto.quarter_hint = classification.quarter_hint
                        stats.transcripts_found += 1
                        announcement, _created = await upsert_announcement(session, dto, company)
                        announcement.is_transcript = classification.is_transcript
                        announcement.is_audio_only = classification.is_audio_only
                        announcement.quarter_hint = dto.quarter_hint or announcement.quarter_hint
                        announcement.call_date = dto.call_date or announcement.call_date
                        source = (
                            FilingSource.BACKFILL
                            if mode == "backfill"
                            else FilingSource(dto.exchange)
                        )
                        filing, created = await create_filing(
                            session,
                            announcement=announcement,
                            company=company,
                            dto=dto,
                            source=source,
                            classification=classification,
                        )
                        if not created:
                            stats.duplicates += 1
                            continue
                        if filing.state == FilingState.DUPLICATE:
                            stats.duplicates += 1
                        else:
                            stats.filings_created += 1
                        session.add(
                            AuditRecord(
                                entity_type="announcement",
                                entity_id=announcement.id,
                                action="discovered",
                                detail={"matched": classification.matched_terms},
                            )
                        )
                        await session.commit()
                        if filing.state != FilingState.DUPLICATE:
                            await transition(
                                session, filing, FilingState.QUEUED,
                                company_name=company.name,
                                message="queued for processing",
                            )
                            await commit_and_publish(session)
                            if filing.state == FilingState.QUEUED:
                                stats.filings.append(filing.id)
        finally:
            await adapter.close()

    async with session_factory() as session:
        loaded_run = await session.get(IngestionRun, run_row.id)
        if loaded_run is not None:
            loaded_run.finished_at = dt.datetime.now(dt.UTC)
            loaded_run.status = "success" if not stats.errors else "partial"
            loaded_run.announcements_seen = stats.announcements_seen
            loaded_run.transcripts_found = stats.transcripts_found
            loaded_run.filings_created = stats.filings_created
            loaded_run.duplicates = stats.duplicates
            loaded_run.detail = stats.as_dict()
            await session.commit()
    return stats


async def ingest_local_file(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    file_path: str,
    company_name: str,
    nse_symbol: str | None = None,
    bse_code: str | None = None,
    quarter: str | None = None,
    call_date: str | None = None,
    source_url: str | None = None,
    headline: str | None = None,
) -> Filing:
    """Ingest a local PDF (offline mode) with the same dedup semantics as URL ingest."""

    from ..db.models import Document, DocumentRole

    path = Path(file_path)
    if not path.exists():
        raise AppError(f"file not found: {file_path}", code="not_found")
    data = path.read_bytes()
    if not data.startswith(b"%PDF-"):
        raise AppError(f"not a PDF: {file_path}", code="bad_request")
    digest = sha256_hex(data)

    settings.ensure_dirs()
    target = settings.documents_dir / digest[:2] / digest[2:4] / f"{digest}.pdf"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    parsed_call_date: dt.date | None = None
    if call_date:
        with contextlib.suppress(ValueError):
            parsed_call_date = dt.date.fromisoformat(call_date)

    watch_company = WatchlistCompany(
        name=company_name, nse_symbol=nse_symbol, bse_code=bse_code
    )
    async with session_factory() as session:
        company = await ensure_company(session, watch_company)
        result = await session.execute(
            select(Document).where(Document.sha256 == digest)
        )
        document = result.scalar_one_or_none()
        if document is None:
            document = Document(
                sha256=digest,
                size_bytes=len(data),
                mime_type="application/pdf",
                path=str(target),
                original_filename=path.name,
            )
            session.add(document)
            await session.flush()

        dto = AnnouncementDTO(
            exchange=Exchange.MANUAL.value,
            external_id=None,
            company_name=company_name,
            headline=headline or f"Offline ingest: {path.name}",
            nse_symbol=nse_symbol,
            bse_code=bse_code,
            attachment_url=source_url,
            attachment_name=path.name,
            quarter_hint=quarter,
            call_date=parsed_call_date,
        )
        if source_url:
            url_hash = sha256_hex(source_url.encode())[:16]
            key = f"MANUAL:file:{digest[:24]}:{url_hash}"
        else:
            key = f"MANUAL:file:{digest[:40]}"
        ann_res = await session.execute(
            select(Announcement).where(Announcement.dedup_key == key)
        )
        announcement = ann_res.scalar_one_or_none()
        if announcement is None:
            announcement = Announcement(
                exchange=Exchange.MANUAL,
                dedup_key=key,
                company_id=company.id,
                headline=dto.headline,
                attachment_url=source_url,
                attachment_name=path.name,
                is_transcript=True,
                quarter_hint=quarter,
                call_date=parsed_call_date,
                raw={"offline": True, "sha256": digest},
            )
            session.add(announcement)
            await session.flush()

        filing, created = await create_filing(
            session,
            announcement=announcement,
            company=company,
            dto=dto,
            source=FilingSource.MANUAL,
        )
        if filing.state != FilingState.DUPLICATE:
            linked = await session.execute(
                select(filing_documents.c.document_id).where(
                    filing_documents.c.filing_id == filing.id,
                    filing_documents.c.document_id == document.id,
                )
            )
            if linked.first() is None:
                await session.execute(
                    filing_documents.insert().values(
                        filing_id=filing.id,
                        document_id=document.id,
                        role=DocumentRole.ORIGINAL.value,
                    )
                )
            if filing.source_url is None:
                filing.source_url = source_url
            if created:
                await transition(
                    session, filing, FilingState.QUEUED,
                    company_name=company.name,
                    message="offline ingest queued",
                )
        await commit_and_publish(session)
        filing_res = await session.execute(
            select(Filing).where(Filing.id == filing.id)
        )
        loaded_filing = filing_res.scalars().first()
        assert loaded_filing is not None
        return loaded_filing


async def ingest_manual_url(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    url: str,
    company_name: str,
    nse_symbol: str | None = None,
    bse_code: str | None = None,
    quarter: str | None = None,
    call_date: str | None = None,
    headline: str | None = None,
) -> Filing:
    """Manual/backfill ingestion of a known transcript URL (CLI + API)."""

    exchange = Exchange.NSE if "nseindia" in url else (
        Exchange.BSE if "bseindia" in url else None
    )
    watch_company = WatchlistCompany(
        name=company_name, nse_symbol=nse_symbol, bse_code=bse_code
    )
    parsed_call_date: dt.date | None = None
    if call_date:
        with contextlib.suppress(ValueError):
            parsed_call_date = dt.date.fromisoformat(call_date)

    async with session_factory() as session:
        company = await ensure_company(session, watch_company)
        dto = AnnouncementDTO(
            exchange=exchange.value if exchange else "MANUAL",
            external_id=None,
            company_name=company_name,
            headline=headline or f"Manual ingest: {url.rsplit('/', 1)[-1]}",
            nse_symbol=nse_symbol,
            bse_code=bse_code,
            attachment_url=url,
            attachment_name=url.rsplit("/", 1)[-1],
            quarter_hint=quarter,
            call_date=parsed_call_date,
        )
        classification = classify_announcement(dto.headline, None, None)
        announcement, _ = await upsert_announcement(session, dto, company)
        announcement.is_transcript = True
        announcement.quarter_hint = quarter
        announcement.call_date = parsed_call_date
        filing, created = await create_filing(
            session,
            announcement=announcement,
            company=company,
            dto=dto,
            source=FilingSource.MANUAL,
            classification=classification,
        )
        await session.commit()
        if not created and filing.state == FilingState.DUPLICATE:
            raise AppError(
                f"transcript already covered by filing {filing.duplicate_of_filing_id}",
                code="conflict",
            )
        if not created:
            return filing
        await transition(
            session, filing, FilingState.QUEUED, company_name=company.name,
            message="manual ingest queued",
        )
        await commit_and_publish(session)
        return filing


async def import_samples(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    samples_dir: str | Path,
) -> dict[str, int]:
    """Idempotently import precomputed sample deliverables into the database.

    Allows reviewers without an LLM API key to inspect the full UI/API against
    real Q2 FY27 transcripts and grounded summaries, clearly tagged as
    ``sample-import`` in their metadata.
    """

    root = Path(samples_dir)
    if not root.exists():
        raise AppError(f"samples directory not found: {root}", code="not_found")

    watchlist = (
        Watchlist.load(settings.watchlist_path)
        if settings.watchlist_path.exists()
        else Watchlist()
    )
    imported = 0
    skipped = 0

    for company_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        pdf_path = company_dir / "transcript.pdf"
        txt_path = company_dir / "transcript.txt"
        summary_json_path = company_dir / "summary.json"
        summary_md_path = company_dir / "summary.md"
        source_json_path = company_dir / "source.json"
        if not (pdf_path.exists() and summary_json_path.exists() and source_json_path.exists()):
            continue

        source_meta = json.loads(source_json_path.read_text(encoding="utf-8"))
        summary_payload = json.loads(summary_json_path.read_text(encoding="utf-8"))
        summary_md = summary_md_path.read_text(encoding="utf-8") if summary_md_path.exists() else ""
        cleaned_text = txt_path.read_text(encoding="utf-8") if txt_path.exists() else ""

        company_name = source_meta.get("company") or summary_payload.get("company")
        nse_symbol = summary_payload.get("nse_symbol")
        bse_code = summary_payload.get("bse_code")
        quarter = source_meta.get("quarter") or summary_payload.get("quarter")
        call_date_str = source_meta.get("call_date") or summary_payload.get("call_date")
        source_url = source_meta.get("source_url") or summary_payload.get("source_url")

        matched_watch = watchlist.match(
            nse_symbol=nse_symbol, bse_code=bse_code, name=company_name
        )
        watch_company = matched_watch or WatchlistCompany(
            name=company_name, nse_symbol=nse_symbol, bse_code=bse_code
        )

        pdf_bytes = pdf_path.read_bytes()
        digest = sha256_hex(pdf_bytes)
        settings.ensure_dirs()
        doc_target = settings.documents_dir / digest[:2] / digest[2:4] / f"{digest}.pdf"
        if not doc_target.exists():
            doc_target.parent.mkdir(parents=True, exist_ok=True)
            doc_target.write_bytes(pdf_bytes)

        dedup_key = f"MANUAL:sample:{digest[:40]}"
        parsed_call_date: dt.date | None = None
        if call_date_str:
            with contextlib.suppress(ValueError):
                parsed_call_date = dt.date.fromisoformat(call_date_str)

        async with session_factory() as session:
            company = await ensure_company(session, watch_company)
            existing_ann = (
                await session.execute(
                    select(Announcement).where(Announcement.dedup_key == dedup_key)
                )
            ).scalar_one_or_none()
            if existing_ann is not None:
                skipped += 1
                continue

            document = (
                await session.execute(select(Document).where(Document.sha256 == digest))
            ).scalar_one_or_none()
            if document is None:
                document = Document(
                    sha256=digest,
                    size_bytes=len(pdf_bytes),
                    mime_type="application/pdf",
                    path=str(doc_target),
                    original_filename=pdf_path.name,
                    pages=source_meta.get("pages"),
                )
                session.add(document)
                await session.flush()

            announcement = Announcement(
                exchange=Exchange.MANUAL,
                dedup_key=dedup_key,
                company_id=company.id,
                headline=f"Precomputed Sample: {company.name} ({quarter})",
                attachment_url=source_url,
                attachment_name=pdf_path.name,
                is_transcript=True,
                quarter_hint=quarter,
                call_date=parsed_call_date,
                raw={"sample_import": True, "source_domain": source_meta.get("source_domain")},
            )
            session.add(announcement)
            await session.flush()

            now = dt.datetime.now(dt.UTC)
            filing = Filing(
                company_id=company.id,
                announcement_id=announcement.id,
                source=FilingSource.MANUAL,
                source_url=source_url,
                state=FilingState.SUMMARIZED,
                quarter=quarter,
                call_date=parsed_call_date,
                started_at=now,
                completed_at=now,
                last_state_change_at=now,
            )
            session.add(filing)
            await session.flush()

            await session.execute(
                filing_documents.insert().values(
                    filing_id=filing.id,
                    document_id=document.id,
                    role=DocumentRole.ORIGINAL.value,
                )
            )
            norm_hash = sha256_hex(re.sub(r"\s+", " ", cleaned_text).strip().lower().encode())
            session.add(
                Transcript(
                    filing_id=filing.id,
                    document_id=document.id,
                    raw_text=cleaned_text,
                    cleaned_text=cleaned_text,
                    normalized_text_hash=norm_hash,
                    page_texts=None,
                    n_pages=source_meta.get("pages"),
                    extraction_mode="pymupdf",
                    needs_ocr=False,
                    speaker_count=source_meta.get("speakers"),
                    word_count=len(cleaned_text.split()),
                )
            )
            processing = summary_payload.get("processing") or {}
            session.add(
                Summary(
                    filing_id=filing.id,
                    company_id=company.id,
                    quarter=quarter,
                    schema_version=summary_payload.get("schema_version", "1.1"),
                    payload=summary_payload,
                    markdown=summary_md,
                    is_latest=True,
                    provider=f"sample-import:{processing.get('provider') or source_meta.get('provider') or 'precomputed'}",
                    model=processing.get("model") or source_meta.get("model"),
                    prompt_version=processing.get("prompt_version"),
                    grounding=summary_payload.get("grounding") or source_meta.get("grounding"),
                    sentiment=summary_payload.get("management_sentiment"),
                )
            )
            await session.commit()
            imported += 1

    return {"imported": imported, "skipped": skipped}
