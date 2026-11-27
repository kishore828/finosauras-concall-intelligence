"""Summarisation: prompts, map-reduce pipeline, grounding, markdown, sentiment."""

from app.summarize.grounding import (
    evidence_matches,
    ground_payload,
    is_forward_looking,
    numbers_present,
)
from app.summarize.markdown import render_markdown
from app.summarize.merge import merge_chunk_outputs
from app.summarize.pipeline import SummarizationPipeline, SummaryContext, SummaryResult
from app.summarize.prompts import PROMPT_VERSION, SUMMARY_SYSTEM
from app.summarize.sentiment import lexicon_tone

__all__ = [
    "PROMPT_VERSION",
    "SummarizationPipeline",
    "SUMMARY_SYSTEM",
    "SummaryContext",
    "SummaryResult",
    "evidence_matches",
    "ground_payload",
    "is_forward_looking",
    "lexicon_tone",
    "merge_chunk_outputs",
    "numbers_present",
    "render_markdown",
]
