"""The filing processing state machine.

Full lifecycle: download -> content verification -> duplicate detection ->
text extraction (with OCR fallback BEFORE transcript verification) ->
chunking -> LLM summary -> grounding/validation -> persistence -> post-commit
WebSocket event publication.

Transient infrastructure failures move the filing to ``RETRY_WAIT`` with
bounded exponential backoff and re-raise so the job layer can retry; permanent
or exhausted failures transition to a terminal failure state.
"""

from __future__ import annotations

import datetime as dt
import random
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..core.config import Settings
from ..core.errors import AppError, DownloadError
from ..core.logging import get_logger
from ..core.security import sha256_hex
from ..db.models import (
    Announcement,
    Company,
    Document,
    DocumentRole,
    ExtractionMode,
    Filing,
    FilingState,
    ProcessingError,
    Summary,
    Transcript,
    filing_documents,
)
from ..extract.chunking import build_chunks
from ..extract.clean import clean_pages
from ..extract.ocr import OcrUnavailableError, extract_with_ocr_fallback, tesseract_available
from ..extract.pdf_text import PageText, extract_pages
from ..extract.speakers import segment_pages
from ..extract.verify import verify_transcript
from ..ingest.download import DownloadService
from ..ingest.metadata import parse_call_date, parse_quarter_label
from ..llm.registry import build_provider
from ..schemas.summary import SUMMARY_SCHEMA_VERSION
from ..summarize.pipeline import SummarizationPipeline, SummaryContext
from .events import build_summary_created_event, bus
from .states import clear_queued_events, commit_and_publish, transition

logger = get_logger(__name__)

_REVISION_RE = re.compile(r"\b(revised|corrigendum|rectified|amended|updated\s+transcript)\b", re.I)


class TerminalState(Exception):
    """Raised when processing reached a terminal (non-retryable) state."""

    def __init__(self, state_value: str, message: str) -> None:
        self.state_value = state_value
        super().__init__(message)


def _normalize_text_for_hash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _is_retryable_exception(exc: Exception) -> bool:
    if isinstance(exc, AppError):
        return bool(getattr(exc, "retryable", False))
    return isinstance(exc, (ConnectionError, TimeoutError, OSError))


def _compute_backoff_seconds(exc: Exception, attempt: int, base_s: int) -> int:
    delay = min(900.0, float(base_s) * (2 ** max(0, attempt - 1)))
    delay += random.uniform(0.0, max(1.0, delay * 0.15))
    retry_after = getattr(exc, "retry_after", None)
    if isinstance(retry_after, (int, float)) and retry_after > 0:
        delay = max(delay, min(900.0, float(retry_after)))
    return max(1, int(round(delay)))


async def process_filing(
    filing_id: int,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    company_name: str | None = None,
) -> str:
    """Run one filing through the whole pipeline; returns its final state."""

    provider = build_provider(settings)
    download_service = DownloadService(settings)
    try:
        async with session_factory() as session:
            filing = await session.get(Filing, filing_id)
            if filing is None:
                raise AppError(f"filing {filing_id} not found", code="not_found")

            company = await session.get(Company, filing.company_id)
            company_name = company_name or (company.name if company else None)
            announcement = (
                await session.get(Announcement, filing.announcement_id)
                if filing.announcement_id
                else None
            )

            if filing.state in FilingState.terminal():
                return filing.state.value

            filing.attempts += 1
            filing.next_retry_at = None
            filing.started_at = filing.started_at or dt.datetime.now(dt.UTC)
            url = filing.source_url or (announcement.attachment_url if announcement else None)
            if announcement and announcement.is_audio_only and not url:
                await transition(
                    session, filing, FilingState.AWAITING_TRANSCRIPT,
                    message="only an audio/recording intimation is available",
                    company_name=company_name,
                )
                await commit_and_publish(session)
                raise TerminalState(FilingState.AWAITING_TRANSCRIPT.value, "audio-only filing")

            try:
                if url:
                    await _download_stage(
                        session, filing, url, download_service, company_name=company_name
                    )
                await _extract_stage(
                    session, filing, settings, announcement=announcement, company_name=company_name
                )
                summary_event = await _summarize_stage(
                    session, filing, settings, provider, company=company,
                    announcement=announcement, company_name=company_name,
                )
                await commit_and_publish(session)
                if summary_event is not None:
                    await bus.publish(summary_event)
                return filing.state.value
            except TerminalState:
                await commit_and_publish(session)
                raise
            except Exception as exc:
                clear_queued_events(session)
                await session.rollback()
                async with session_factory() as error_session:
                    await _record_failure(error_session, filing_id, exc, settings)
                    await commit_and_publish(error_session)
                raise
    finally:
        if provider is not None:
            await provider.close()


async def _download_stage(
    session: AsyncSession,
    filing: Filing,
    url: str,
    download_service: DownloadService,
    *,
    company_name: str | None,
) -> None:
    if filing.documents:
        linked = await session.execute(
            select(filing_documents.c.filing_id).where(
                filing_documents.c.document_id == filing.documents[0].id,
                filing_documents.c.filing_id != filing.id,
            )
        )
        other = linked.first()
        if other is not None:
            filing.duplicate_of_filing_id = other.filing_id
            await transition(
                session, filing, FilingState.DUPLICATE,
                message=f"identical PDF already processed as filing {other.filing_id}",
                company_name=company_name,
            )
            raise TerminalState(FilingState.DUPLICATE.value, "duplicate content")
        logger.info("filing %d already has a document; skipping download", filing.id)
        return

    await transition(
        session, filing, FilingState.DOWNLOADING,
        message=f"downloading {url}", company_name=company_name,
    )
    await commit_and_publish(session)
    try:
        result, path = await download_service.fetch_and_store(url)
    except DownloadError as exc:
        if exc.retryable:
            raise
        filing.failure_reason = str(exc)
        state = FilingState.UNAVAILABLE if "404" in str(exc) else FilingState.DOWNLOAD_FAILED
        await transition(session, filing, state, message=str(exc), company_name=company_name)
        await commit_and_publish(session)
        raise TerminalState(state.value, str(exc)) from exc

    existing = await session.execute(
        select(Document).where(Document.sha256 == result.sha256)
    )
    document = existing.scalar_one_or_none()
    if document is None:
        document = Document(
            sha256=result.sha256,
            size_bytes=result.size_bytes,
            mime_type=result.content_type,
            path=str(path),
            original_filename=result.filename,
        )
        session.add(document)
        await session.flush()
    else:
        linked = await session.execute(
            select(filing_documents.c.filing_id).where(
                filing_documents.c.document_id == document.id,
                filing_documents.c.filing_id != filing.id,
            )
        )
        other = linked.first()
        if other is not None:
            filing.duplicate_of_filing_id = other.filing_id
            await transition(
                session, filing, FilingState.DUPLICATE,
                message=f"identical PDF already processed as filing {other.filing_id}",
                company_name=company_name,
                data={"duplicate_of": other.filing_id, "sha256": result.sha256},
            )
            await commit_and_publish(session)
            raise TerminalState(FilingState.DUPLICATE.value, "duplicate content")

    await session.execute(
        filing_documents.insert().values(
            filing_id=filing.id, document_id=document.id, role=DocumentRole.ORIGINAL.value
        )
    )
    await session.flush()
    # Keep relationship populated in the current session without a stale empty list.
    await session.refresh(filing, attribute_names=["documents"])


async def _extract_stage(
    session: AsyncSession,
    filing: Filing,
    settings: Settings,
    *,
    announcement: Announcement | None,
    company_name: str | None,
) -> None:
    # Idempotency on retry: if a valid transcript was already persisted, reuse it.
    if filing.transcript is not None and filing.transcript.cleaned_text.strip():
        page_texts = [item["text"] for item in (filing.transcript.page_texts or [])]
        pages = [
            PageText(number=item["page"], text=item["text"], width=0, height=0)
            for item in (filing.transcript.page_texts or [])
        ]
        segmentation = segment_pages(pages)
        chunks, _ = build_chunks(segmentation, page_texts)
        filing._chunks = chunks  # type: ignore[attr-defined]
        logger.info("filing %d reusing persisted transcript for retry", filing.id)
        return

    await transition(
        session, filing, FilingState.EXTRACTING,
        message="extracting PDF pages", company_name=company_name,
    )
    await commit_and_publish(session)

    assert filing.documents, "download stage must provide a document"
    document = filing.documents[0]
    try:
        raw_pages = extract_pages(document.path)
    except Exception as exc:  # noqa: BLE001 - corrupt PDF must fail cleanly
        filing.failure_reason = f"corrupt or unreadable PDF: {type(exc).__name__}"
        await transition(
            session, filing, FilingState.FAILED,
            message=filing.failure_reason, company_name=company_name,
        )
        raise TerminalState(FilingState.FAILED.value, filing.failure_reason) from exc

    if not raw_pages:
        filing.failure_reason = "PDF has no extractable pages"
        await transition(
            session, filing, FilingState.FAILED,
            message="PDF has no extractable pages", company_name=company_name,
        )
        raise TerminalState(FilingState.FAILED.value, "no extractable pages")

    document.pages = len(raw_pages)

    # Phase 4 fix: OCR MUST run BEFORE transcript verification so scanned/image-only
    # transcripts are recovered before verify_transcript inspects the text.
    needs_ocr = any(len(page.text.strip()) < 40 for page in raw_pages)
    mode = ExtractionMode.PYMUPDF
    if needs_ocr:
        filing.needs_ocr = True
        if tesseract_available():
            try:
                raw_pages, outcome = extract_with_ocr_fallback(document.path, raw_pages)
                mode = ExtractionMode(outcome.mode)
            except OcrUnavailableError:
                mode = ExtractionMode.PYMUPDF
        else:
            mode = ExtractionMode.PYMUPDF

    if not any(page.text.strip() for page in raw_pages):
        filing.failure_reason = "OCR required: PDF has no native text and tesseract is unavailable or returned empty text"
        await transition(
            session, filing, FilingState.NEEDS_OCR,
            message=filing.failure_reason,
            company_name=company_name,
        )
        raise TerminalState(FilingState.NEEDS_OCR.value, "ocr required")

    await transition(
        session, filing, FilingState.VERIFYING,
        message="verifying document content", company_name=company_name,
    )
    await commit_and_publish(session)

    verification = verify_transcript(raw_pages)
    if not verification.ok:
        filing.failure_reason = verification.reason
        session.add(
            ProcessingError(
                filing_id=filing.id, stage="verify", error_type="not_a_transcript",
                message=verification.reason, detail=verification.signals,
            )
        )
        await transition(
            session, filing, FilingState.NOT_A_TRANSCRIPT,
            message=verification.reason, company_name=company_name,
            data=verification.signals,
        )
        raise TerminalState(FilingState.NOT_A_TRANSCRIPT.value, verification.reason)

    cleaned = clean_pages([page.text for page in raw_pages])
    joined_cleaned = "\n".join(cleaned)
    norm_hash = sha256_hex(_normalize_text_for_hash(joined_cleaned).encode())

    # Backfill quarter / call date from the transcript cover pages when the
    # exchange announcement subject omitted them (common on NSE/BSE intimations).
    head_text = "\n".join(cleaned[:2])
    if not filing.quarter and head_text.strip():
        inferred_quarter = parse_quarter_label(head_text)
        if inferred_quarter:
            filing.quarter = inferred_quarter
    if filing.call_date is None and head_text.strip():
        inferred_call_date = parse_call_date(head_text, fallback_dates=True)
        if inferred_call_date is not None:
            filing.call_date = inferred_call_date

    # Normalized transcript text dedup / revision handling (Phase 5).
    if joined_cleaned.strip():
        other_transcript = (
            await session.execute(
                select(Transcript)
                .join(Filing, Transcript.filing_id == Filing.id)
                .where(
                    Transcript.normalized_text_hash == norm_hash,
                    Transcript.filing_id != filing.id,
                    Filing.company_id == filing.company_id,
                    Filing.state == FilingState.SUMMARIZED,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if other_transcript is not None:
            filing.duplicate_of_filing_id = other_transcript.filing_id
            await transition(
                session, filing, FilingState.DUPLICATE,
                message=f"normalized transcript text matches filing {other_transcript.filing_id}",
                company_name=company_name,
                data={"duplicate_of": other_transcript.filing_id, "normalized_text_hash": norm_hash},
            )
            raise TerminalState(FilingState.DUPLICATE.value, "duplicate normalized transcript text")

    if filing.quarter and announcement and _REVISION_RE.search(announcement.headline or ""):
        prior_same_q = (
            await session.execute(
                select(Filing)
                .where(
                    Filing.company_id == filing.company_id,
                    Filing.quarter == filing.quarter,
                    Filing.id != filing.id,
                    Filing.state == FilingState.SUMMARIZED,
                )
                .order_by(Filing.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if prior_same_q is not None:
            filing.supersedes_filing_id = prior_same_q.id

    segmentation = segment_pages(
        [
            PageText(number=i + 1, text=text, width=page.width, height=page.height)
            for i, (text, page) in enumerate(zip(cleaned, raw_pages, strict=True))
        ]
    )
    chunks, _by_turns = build_chunks(segmentation, cleaned)

    raw_text = "\n\n".join(f"[[page {p.number}]]\n{p.text}" for p in raw_pages)
    page_texts_json = [
        {"page": page.number, "text": text}
        for page, text in zip(raw_pages, cleaned, strict=True)
    ]
    word_count = sum(len(text.split()) for text in cleaned)

    if filing.transcript is None:
        transcript = Transcript(
            filing_id=filing.id,
            document_id=document.id,
            raw_text=raw_text,
            cleaned_text=joined_cleaned,
            normalized_text_hash=norm_hash,
            page_texts=page_texts_json,
            n_pages=len(raw_pages),
            extraction_mode=mode,
            needs_ocr=filing.needs_ocr,
            speaker_count=segmentation.speaker_count,
            word_count=word_count,
        )
        session.add(transcript)
        await session.flush()
        filing.transcript = transcript
    else:
        filing.transcript.raw_text = raw_text
        filing.transcript.cleaned_text = joined_cleaned
        filing.transcript.normalized_text_hash = norm_hash
        filing.transcript.page_texts = page_texts_json
        filing.transcript.n_pages = len(raw_pages)
        filing.transcript.extraction_mode = mode
        filing.transcript.needs_ocr = filing.needs_ocr
        filing.transcript.speaker_count = segmentation.speaker_count
        filing.transcript.word_count = word_count
        await session.flush()

    filing._chunks = chunks  # type: ignore[attr-defined]


async def _summarize_stage(
    session: AsyncSession,
    filing: Filing,
    settings: Settings,
    provider,  # noqa: ANN001
    *,
    company: Company | None,
    announcement: Announcement | None,
    company_name: str | None,
):
    chunks = getattr(filing, "_chunks", None)
    transcript = filing.transcript
    if not chunks:
        assert transcript is not None
        page_texts = [item["text"] for item in (transcript.page_texts or [])]
        pages = [
            PageText(number=item["page"], text=item["text"], width=0, height=0)
            for item in (transcript.page_texts or [])
        ]
        segmentation = segment_pages(pages)
        chunks, _ = build_chunks(segmentation, page_texts)

    await transition(
        session, filing, FilingState.SUMMARIZING,
        message=f"summarising {len(chunks)} chunks", company_name=company_name,
    )
    await commit_and_publish(session)

    assert transcript is not None
    page_texts = [item["text"] for item in (transcript.page_texts or [])]
    source = filing.source.value if filing.source else "manual"
    ctx = SummaryContext(
        company=company.name if company else "Unknown",
        quarter=filing.quarter or "unknown quarter",
        source="company-ir" if source in {"manual", "backfill"} else source,
        call_date=filing.call_date.isoformat() if filing.call_date else None,
        source_url=filing.source_url,
        nse_symbol=_identifier(company, "nse_symbol"),
        bse_code=_identifier(company, "bse_code"),
    )
    pipeline = SummarizationPipeline(provider, settings)
    result = await pipeline.run(chunks, page_texts, ctx)

    await transition(
        session, filing, FilingState.VALIDATING,
        message="grounding checks passed", company_name=company_name,
        data={"dropped": result.grounding.get("points_dropped", 0)},
    )

    # Idempotency: only one latest summary per filing.
    existing_summaries = (
        await session.execute(
            select(Summary).where(Summary.filing_id == filing.id, Summary.is_latest)
        )
    ).scalars().all()
    for existing in existing_summaries:
        existing.is_latest = False

    summary = Summary(
        filing_id=filing.id,
        company_id=filing.company_id,
        quarter=filing.quarter,
        schema_version=SUMMARY_SCHEMA_VERSION,
        payload=result.payload,
        markdown=result.markdown,
        is_latest=True,
        provider=result.provider,
        model=result.model,
        prompt_version=(result.payload.get("processing") or {}).get("prompt_version"),
        grounding=result.grounding,
        sentiment=result.payload.get("management_sentiment"),
        usage=result.usage,
    )
    session.add(summary)
    await session.flush()

    filing.quarter = filing.quarter or (
        result.payload.get("quarter")
        if result.payload.get("quarter") != "unknown quarter"
        else filing.quarter
    )
    filing.failure_reason = None
    await transition(
        session, filing, FilingState.SUMMARIZED,
        message="summary ready", company_name=company_name,
        data={"summary_id": summary.id},
    )
    return build_summary_created_event(
        filing_id=filing.id,
        summary_id=summary.id,
        company_id=filing.company_id,
        company=company_name or ctx.company,
        nse_symbol=ctx.nse_symbol,
        bse_code=ctx.bse_code,
        quarter=filing.quarter,
        source_exchange=source,
        source_url=filing.source_url,
        summary_payload=result.payload,
    )


def _identifier(company: Company | None, kind: str) -> str | None:
    if company is None:
        return None
    for identifier in company.identifiers:
        if identifier.kind.value == kind:
            return identifier.value
    return None


async def _record_failure(
    session: AsyncSession,
    filing_id: int,
    exc: Exception,
    settings: Settings,
) -> None:
    filing = await session.get(Filing, filing_id)
    if filing is None:
        return
    company = await session.get(Company, filing.company_id)
    company_name = company.name if company else None
    filing.error_count += 1
    filing.failure_reason = f"{type(exc).__name__}: {exc}"[:500]
    session.add(
        ProcessingError(
            filing_id=filing_id,
            stage="pipeline",
            error_type=type(exc).__name__,
            message=str(exc)[:500],
        )
    )
    if filing.state in FilingState.terminal():
        return

    now = dt.datetime.now(dt.UTC)
    if _is_retryable_exception(exc) and filing.attempts < filing.max_attempts:
        delay = _compute_backoff_seconds(exc, filing.attempts, settings.retry_backoff_base_s)
        filing.next_retry_at = now + dt.timedelta(seconds=delay)
        await transition(
            session,
            filing,
            FilingState.RETRY_WAIT,
            message=f"retryable error ({type(exc).__name__}); next retry in {delay}s",
            company_name=company_name,
            data={"attempt": filing.attempts, "next_retry_at": filing.next_retry_at.isoformat()},
        )
    else:
        filing.next_retry_at = None
        await transition(
            session,
            filing,
            FilingState.FAILED,
            message=filing.failure_reason,
            company_name=company_name,
            data={"attempt": filing.attempts, "retryable": False},
        )
