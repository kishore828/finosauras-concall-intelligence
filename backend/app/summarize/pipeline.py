"""Summarisation pipeline: chunk map -> deterministic merge -> LLM assembly
-> grounding checks -> strict validation -> Markdown.

Long transcripts (15-40+ pages) are handled hierarchically: each chunk is
summarised independently (map, run concurrently with bounded concurrency and
JSON-repair retry), chunk outputs are merged deterministically, and if the
merged digest exceeds the final-stage prompt budget it is compacted cleanly by
removing trailing items per section while keeping valid JSON. Every numeric and
evidential claim is checked against the source pages before strict v1.1 schema
validation.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Literal, cast

from pydantic import ValidationError

from ..core.config import Settings, get_settings
from ..core.errors import LLMError
from ..core.logging import get_logger
from ..extract.chunking import Chunk
from ..llm.base import ChatMessage, LLMProvider
from ..llm.json_utils import extract_json
from ..schemas.summary import (
    SUMMARY_SCHEMA_VERSION,
    CommentaryItem,
    EvidencePoint,
    GuidanceItem,
    KeyMetricItem,
    ManagementSentiment,
    ProcessingMeta,
    QAItem,
    SegmentPerformanceItem,
    SummaryPayload,
)
from .grounding import ground_payload
from .markdown import render_markdown
from .merge import merge_chunk_outputs
from .prompts import (
    _MAP_JSON_SHAPE,
    FINAL_PROMPT,
    MAP_PROMPT,
    PROMPT_VERSION,
    SUMMARY_SYSTEM,
)
from .sentiment import lexicon_tone

logger = get_logger(__name__)

_MAP_FIELDS = (
    "key_developments",
    "management_commentary",
    "financial_performance",
    "revenue_profitability",
    "segment_performance",
    "guidance",
    "management_outlook",
    "key_metrics",
    "notable_qa",
    "risks",
    "strategic_initiatives",
)

# caps for the digest handed to the final LLM call
_DIGEST_CAPS = {
    "key_developments": 12,
    "management_commentary": 12,
    "financial_performance": 14,
    "revenue_profitability": 12,
    "segment_performance": 12,
    "guidance": 12,
    "management_outlook": 10,
    "key_metrics": 20,
    "notable_qa": 10,
    "risks": 10,
    "strategic_initiatives": 10,
}

_FINAL_DIGEST_CHAR_BUDGET = 26000


@dataclass
class SummaryContext:
    company: str
    quarter: str
    source: str
    call_date: str | None = None
    source_url: str | None = None
    nse_symbol: str | None = None
    bse_code: str | None = None


@dataclass
class SummaryResult:
    payload: dict
    markdown: str
    grounding: dict
    usage: dict
    provider: str | None
    model: str | None
    warnings: list[str] = field(default_factory=list)


_ALLOWED_KEYS: dict[str, frozenset[str]] = {
    "tldr": frozenset(EvidencePoint.model_fields),
    "key_developments": frozenset(EvidencePoint.model_fields),
    "management_commentary": frozenset(CommentaryItem.model_fields),
    "financial_performance": frozenset(EvidencePoint.model_fields),
    "revenue_profitability": frozenset(EvidencePoint.model_fields),
    "segment_performance": frozenset(SegmentPerformanceItem.model_fields),
    "guidance": frozenset(GuidanceItem.model_fields),
    "management_outlook": frozenset(EvidencePoint.model_fields),
    "key_metrics": frozenset(KeyMetricItem.model_fields),
    "notable_qa": frozenset(QAItem.model_fields),
    "risks": frozenset(EvidencePoint.model_fields),
    "strategic_initiatives": frozenset(EvidencePoint.model_fields),
}


_REQUIRED_NONEMPTY: dict[str, tuple[str, ...]] = {
    "tldr": ("point",),
    "key_developments": ("point",),
    "management_commentary": ("point",),
    "financial_performance": ("point",),
    "revenue_profitability": ("point",),
    "segment_performance": ("segment", "notes"),
    "guidance": ("point",),
    "management_outlook": ("point",),
    "key_metrics": ("metric", "value"),
    "notable_qa": ("question", "answer"),
    "risks": ("point",),
    "strategic_initiatives": ("point",),
}


def _coerce_text(value: object) -> str | None:
    """Coerce a scalar LLM field into a stripped non-empty string, or None."""

    if value is None or isinstance(value, (dict, list, bool)):
        return None
    text = str(value).strip()
    return text or None


def _sanitize_llm_items(payload: dict, warnings: list[str]) -> None:
    """Normalize schema fields, strip stray keys, and drop incomplete items."""

    stripped_count = 0
    dropped_count = 0
    for field_name, allowed in _ALLOWED_KEYS.items():
        items = payload.get(field_name)
        if not isinstance(items, list):
            continue
        required = _REQUIRED_NONEMPTY.get(field_name, ())
        cleaned: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                dropped_count += 1
                continue
            extra = set(item.keys()) - allowed
            if extra:
                stripped_count += len(extra)
                item = {k: v for k, v in item.items() if k in allowed}
            else:
                item = dict(item)

            if "page" in item:
                raw_page = item["page"]
                try:
                    page_num = int(raw_page) if raw_page is not None and not isinstance(raw_page, bool) else None
                except (TypeError, ValueError):
                    page_num = None
                item["page"] = page_num if page_num is not None and page_num >= 1 else None

            if field_name == "notable_qa" and not _coerce_text(item.get("asked_by")):
                item["asked_by"] = "Analyst"

            # Coerce scalar string fields so int/float metric values do not crash validation.
            for k in list(item.keys()):
                if k == "page":
                    continue
                if k in required:
                    coerced = _coerce_text(item.get(k))
                    item[k] = coerced
                elif item.get(k) is not None and not isinstance(item.get(k), str):
                    item[k] = _coerce_text(item.get(k))

            if any(not item.get(req) for req in required):
                dropped_count += 1
                continue
            cleaned.append(item)
        payload[field_name] = cleaned
    if stripped_count:
        warnings.append(f"stripped {stripped_count} stray extra key(s) from LLM items")
    if dropped_count:
        warnings.append(f"dropped {dropped_count} malformed or null-required LLM item(s)")


def _compact_digest(capped: dict[str, list], budget: int, warnings: list[str]) -> str:
    """Ensure the digest serialises to valid JSON within ``budget`` characters."""

    digest = json.dumps(capped, ensure_ascii=False, default=str)
    if len(digest) <= budget:
        return digest
    trimmed = {k: list(v) for k, v in capped.items()}
    while len(digest) > budget:
        # Trim the longest non-empty section (preserving key_metrics/financials longest).
        longest_key = max(
            (k for k, v in trimmed.items() if v),
            key=lambda k: len(trimmed[k]) - (2 if k in {"key_metrics", "financial_performance"} else 0),
            default=None,
        )
        if longest_key is None:
            break
        trimmed[longest_key].pop()
        digest = json.dumps(trimmed, ensure_ascii=False, default=str)
    warnings.append(f"digest compacted cleanly to {len(digest)} chars for final stage")
    return digest


class SummarizationPipeline:
    def __init__(self, provider: LLMProvider | None, settings: Settings | None = None) -> None:
        self.provider = provider
        self.settings = settings or get_settings()
        self._semaphore = asyncio.Semaphore(self.settings.llm_max_concurrency)
        self._usage: list[dict] = []

    async def _complete_json(self, messages: list[ChatMessage]) -> dict:
        if self.provider is None:
            raise LLMError("no LLM provider configured", retryable=False)
        last_exc: Exception | None = None
        for attempt in range(2):
            call_messages = list(messages)
            if attempt == 1:
                call_messages.append(
                    ChatMessage(
                        role="user",
                        content="Your previous reply was not a valid JSON object. Return ONLY a valid JSON object matching the schema.",
                    )
                )
            response = await self.provider.complete(call_messages, response_json=True)
            self._usage.append(response.usage or {})
            try:
                data = extract_json(response.content)
            except ValueError as exc:
                last_exc = exc
                continue
            if isinstance(data, dict):
                return data
            last_exc = ValueError("LLM output is not a JSON object")
        raise ValueError(f"LLM returned invalid JSON after retry: {last_exc}")

    async def _map_chunk(
        self, chunk: Chunk, ctx: SummaryContext, index: int, total: int
    ) -> dict:
        if chunk.section == "qa":
            hint = "Focus especially on analyst questions and management answers (notable_qa)."
        elif chunk.section == "opening":
            hint = "This chunk opens the call; capture opening remarks and management commentary."
        else:
            hint = ""
        prompt = MAP_PROMPT.format(
            chunk_index=index + 1,
            chunk_total=total,
            company=ctx.company,
            quarter=ctx.quarter,
            section_hint=hint,
            shape=_MAP_JSON_SHAPE,
            chunk_text=chunk.text,
        )
        async with self._semaphore:
            data = await self._complete_json(
                [
                    ChatMessage(role="system", content=SUMMARY_SYSTEM),
                    ChatMessage(role="user", content=prompt),
                ]
            )
        return {key: value for key, value in data.items() if isinstance(value, list)}

    async def _final_stage(
        self, merged: dict, ctx: SummaryContext, warnings: list[str]
    ) -> dict:
        capped: dict[str, list] = {}
        for name, cap in _DIGEST_CAPS.items():
            items = merged.get(name, [])
            if len(items) > cap:
                warnings.append(f"digest for {name} capped from {len(items)} to {cap} items for TL;DR")
                items = items[:cap]
            capped[name] = items
        digest = _compact_digest(capped, _FINAL_DIGEST_CHAR_BUDGET, warnings)

        prompt = FINAL_PROMPT.format(
            company=ctx.company,
            quarter=ctx.quarter,
            call_date=ctx.call_date or "unknown",
            digest=digest,
        )
        return await self._complete_json(
            [
                ChatMessage(role="system", content=SUMMARY_SYSTEM),
                ChatMessage(role="user", content=prompt),
            ]
        )

    async def run(
        self,
        chunks: list[Chunk],
        page_texts: list[str],
        ctx: SummaryContext,
    ) -> SummaryResult:
        if self.provider is None:
            raise LLMError(
                "no LLM provider configured (LLM_PROVIDER=none)",
                retryable=False,
            )
        started = time.monotonic()
        warnings: list[str] = []
        self._usage = []

        total = len(chunks)
        if total == 0:
            raise LLMError("cannot summarise an empty transcript", retryable=False)
        if total > self.settings.max_summary_chunks:
            warnings.append(
                f"transcript chunk count {total} exceeds {self.settings.max_summary_chunks}; "
                "extra chunks were skipped"
            )
        selected = chunks[: self.settings.max_summary_chunks]

        results = await asyncio.gather(
            *[
                self._map_chunk(chunk, ctx, i, len(selected))
                for i, chunk in enumerate(selected)
            ],
            return_exceptions=True,
        )
        outputs: list[dict] = []
        failed_chunks = 0
        for i, result in enumerate(results):
            if isinstance(result, BaseException):
                failed_chunks += 1
                logger.warning(
                    "map stage failed for chunk %d: %s: %s",
                    i + 1,
                    type(result).__name__,
                    str(result)[:200],
                )
                warnings.append(f"chunk {i + 1} map stage failed ({type(result).__name__})")
            else:
                outputs.append(result)

        if not outputs:
            raise LLMError("every map-stage LLM call failed; summary aborted", retryable=True)
        # Do not silently emit a half-missing summary when significant chunks failed.
        if len(selected) >= 4 and failed_chunks > max(1, len(selected) // 4):
            raise LLMError(
                f"too many map-stage chunks failed ({failed_chunks}/{len(selected)}); retrying",
                retryable=True,
            )

        merged = merge_chunk_outputs(outputs)
        final = await self._final_stage(merged, ctx, warnings)

        payload: dict = {
            "schema_version": SUMMARY_SCHEMA_VERSION,
            "company": ctx.company,
            "quarter": ctx.quarter,
            "call_date": ctx.call_date,
            "source": ctx.source,
            "source_url": ctx.source_url,
            "nse_symbol": ctx.nse_symbol,
            "bse_code": ctx.bse_code,
            "scrip_code": ctx.bse_code,
        }
        for field_name in _MAP_FIELDS:
            payload[field_name] = merged.get(field_name, [])

        tldr = final.get("tldr") or []
        if isinstance(tldr, list):
            payload["tldr"] = [item for item in tldr if isinstance(item, dict)][:6]
        missing = final.get("missing_fields")
        if isinstance(missing, list):
            payload["missing_fields"] = [str(m) for m in missing][:12]

        sentiment = self._sentiment(final, merged, warnings)
        payload["management_sentiment"] = sentiment

        _sanitize_llm_items(payload, warnings)
        payload, grounding_report = ground_payload(payload, page_texts)
        grounding = grounding_report.model_dump()
        if not payload.get("tldr"):
            fallback = payload.get("financial_performance") or payload.get(
                "key_developments"
            ) or []
            if not fallback:
                raise LLMError(
                    "no groundable content survived validation; summary aborted",
                    retryable=True,
                )
            payload["tldr"] = fallback[:3]
            grounding["notes"] = list(grounding.get("notes", [])) + [
                "TL;DR rebuilt from grounded financial/development points "
                "(LLM TL;DR failed grounding)"
            ]
            grounding["verdict"] = "warning"

        processing = ProcessingMeta(
            provider=getattr(self.provider, "name", None),
            model=getattr(self.provider, "model", None),
            prompt_version=PROMPT_VERSION,
            chunks=len(selected),
            duration_s=round(time.monotonic() - started, 2),
            warnings=warnings,
        )
        payload["grounding"] = grounding
        payload["processing"] = processing.model_dump()
        payload["processing"]["warnings"] = warnings

        try:
            validated = SummaryPayload.model_validate(payload)
        except ValidationError as exc:
            raise LLMError(
                f"summary failed strict schema validation: {exc.errors()[:3]}",
                retryable=True,
            ) from exc

        return SummaryResult(
            payload=validated.model_dump(),
            markdown=render_markdown(validated.model_dump()),
            grounding=grounding,
            usage=_aggregate_usage(self._usage),
            provider=processing.provider,
            model=processing.model,
            warnings=warnings,
        )

    def _sentiment(
        self, final: dict, merged: dict, warnings: list[str]
    ) -> dict:
        raw = final.get("management_sentiment")
        if isinstance(raw, dict):
            try:
                validated = ManagementSentiment.model_validate(raw)
                return validated.model_dump()
            except ValidationError:
                warnings.append("LLM sentiment invalid; fell back to lexicon scoring")
        text_parts: list[str] = []
        for item in merged.get("management_commentary", []):
            text_parts.append(str(item.get("point", "")))
        text_parts.extend(str(m.get("point", "")) for m in merged.get("management_outlook", []))
        score, label = lexicon_tone(" ".join(text_parts))
        overall = cast(Literal["positive", "neutral", "cautious", "negative"], label)
        confidence = 0.5 if raw is not None else 0.35
        if overall == "neutral" and score == 0:
            confidence = min(confidence, 0.4)
        return ManagementSentiment(
            overall=overall,
            confidence=confidence,
            tone_score=score,
            rationale="Lexicon-based tone scoring over management commentary "
            "(LLM sentiment was missing or invalid).",
        ).model_dump()


def _aggregate_usage(usages: list[dict]) -> dict:
    totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls": 0}
    for usage in usages:
        totals["calls"] += 1
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = usage.get(key)
            if isinstance(value, (int, float)):
                totals[key] += int(value)
    return totals
