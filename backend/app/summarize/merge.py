"""Deterministic merge of map-stage outputs (the "reduce" without an LLM).

Near-duplicate points across chunks are collapsed (normalised token-set
similarity); page references and evidence quotes are preserved from the
richest occurrence. A deterministic reduce was chosen over LLM re-synthesis
because it cannot introduce new facts - see docs/ARCHITECTURE trade-offs.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

_LIST_FIELDS = (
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

_PUNCT_RE = re.compile(r"[^\w\s]")


def _key(text: str) -> str:
    return _PUNCT_RE.sub(" ", text.lower()).strip()


def _similar(a: str, b: str, threshold: float = 0.82) -> bool:
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    if len(ka) > 400 or len(kb) > 400:
        ka, kb = ka[:400], kb[:400]
    return SequenceMatcher(None, ka, kb).ratio() >= threshold


def _richer(new: dict, old: dict) -> dict:
    """Prefer the item with more grounding metadata and longer content."""

    def richness(item: dict) -> int:
        return (
            bool(item.get("evidence"))
            + (1 if item.get("page") is not None else 0)
            + len(str(item.get("notes", item.get("point", item.get("answer", "")))))
        )

    return new if richness(new) >= richness(old) else old


def _merge_list(items: list[dict], *, text_field: str, threshold: float) -> list[dict]:
    merged: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get(text_field, "")).strip()
        if not text:
            continue
        for position, existing in enumerate(merged):
            if _similar(str(existing.get(text_field, "")), text, threshold):
                merged[position] = _richer(item, existing)
                break
        else:
            merged.append(item)
    return merged


def merge_chunk_outputs(chunk_outputs: list[dict]) -> dict:
    """Merge per-chunk extraction JSONs into one digest dict."""

    digest: dict[str, list[dict]] = {}
    for output in chunk_outputs:
        if not isinstance(output, dict):
            continue
        for field_name in _LIST_FIELDS:
            values = output.get(field_name)
            if isinstance(values, list):
                digest.setdefault(field_name, []).extend(
                    item for item in values if isinstance(item, dict)
                )

    merged: dict[str, list[dict]] = {}
    for field_name, items in digest.items():
        text_field = "notes" if field_name == "segment_performance" else "point"
        if field_name == "key_metrics":
            text_field = "value"
        if field_name == "notable_qa":
            text_field = "question"
        merged[field_name] = _merge_list(items, text_field=text_field, threshold=0.82)
    return merged
