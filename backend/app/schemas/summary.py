"""Strict summary schema (v1.1).

The assignment's reference schema is:
    company, scrip_code, nse_symbol, quarter ("Q1 FY26"), call_date, source,
    source_url, tldr[], management_commentary[], guidance[],
    segment_performance[{segment, notes}], key_metrics[{metric, value, context}],
    notable_qa[{question, answer, asked_by}], risks[]

v1.1 keeps every one of those field names and types and enriches each point
with grounding metadata (``evidence`` quote + ``page`` reference), adds the
sections the brief asks for in prose (financial performance, revenue and
profitability, outlook, strategic initiatives, business developments) plus
management sentiment and an explicit ``missing_fields`` list. Unknown extra
keys are forbidden so malformed LLM output fails validation loudly instead of
silently reaching the frontend.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SUMMARY_SCHEMA_VERSION = "1.1"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EvidencePoint(StrictModel):
    """A factual statement, backed by a verbatim quote and page reference."""

    point: str
    evidence: str | None = Field(
        default=None, description="short verbatim quote from the transcript"
    )
    page: int | None = Field(default=None, ge=1)


class CommentaryItem(EvidencePoint):
    speaker: str | None = None
    tone: str | None = None


class GuidanceItem(EvidencePoint):
    area: str | None = None
    timeline: str | None = None


class SegmentPerformanceItem(StrictModel):
    """Assignment shape {segment, notes} plus grounding metadata."""

    segment: str
    notes: str
    evidence: str | None = None
    page: int | None = Field(default=None, ge=1)


class KeyMetricItem(StrictModel):
    """Assignment shape {metric, value, context} plus grounding metadata."""

    metric: str
    value: str
    change_yoy: str | None = None
    period: str | None = None
    context: str | None = None
    evidence: str | None = None
    page: int | None = Field(default=None, ge=1)


class QAItem(StrictModel):
    """Assignment shape {question, answer, asked_by} plus grounding metadata."""

    question: str
    answer: str
    asked_by: str
    asked_by_role: str | None = None
    topic: str | None = None
    evidence: str | None = None
    page: int | None = Field(default=None, ge=1)


class ManagementSentiment(StrictModel):
    overall: Literal["positive", "neutral", "cautious", "negative"]
    confidence: float = Field(ge=0.0, le=1.0)
    tone_score: float | None = Field(default=None, ge=-1.0, le=1.0)
    rationale: str


class GroundingReport(StrictModel):
    points_checked: int = 0
    points_dropped: int = 0
    numeric_checks_failed: int = 0
    forward_look_checks_failed: int = 0
    verdict: Literal["pass", "warning"] = "pass"
    notes: list[str] = Field(default_factory=list)


class ProcessingMeta(StrictModel):
    provider: str | None = None
    model: str | None = None
    prompt_version: str
    chunks: int = 0
    duration_s: float | None = None
    warnings: list[str] = Field(default_factory=list)


class SummaryPayload(StrictModel):
    schema_version: Literal["1.1"] = "1.1"
    company: str
    nse_symbol: str | None = None
    bse_code: str | None = None
    scrip_code: str | None = None
    quarter: str
    call_date: str | None = None
    source: str
    source_url: str | None = None

    tldr: list[EvidencePoint] = Field(min_length=1, max_length=6)
    key_developments: list[EvidencePoint] = Field(default_factory=list)
    management_commentary: list[CommentaryItem] = Field(default_factory=list)
    financial_performance: list[EvidencePoint] = Field(default_factory=list)
    revenue_profitability: list[EvidencePoint] = Field(default_factory=list)
    segment_performance: list[SegmentPerformanceItem] = Field(default_factory=list)
    guidance: list[GuidanceItem] = Field(default_factory=list)
    management_outlook: list[EvidencePoint] = Field(default_factory=list)
    key_metrics: list[KeyMetricItem] = Field(default_factory=list)
    notable_qa: list[QAItem] = Field(default_factory=list)
    risks: list[EvidencePoint] = Field(default_factory=list)
    strategic_initiatives: list[EvidencePoint] = Field(default_factory=list)

    management_sentiment: ManagementSentiment
    missing_fields: list[str] = Field(default_factory=list)
    grounding: GroundingReport | None = None
    processing: ProcessingMeta | None = None
