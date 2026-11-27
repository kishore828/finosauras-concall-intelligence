"""Robust JSON extraction from LLM output.

Models occasionally wrap JSON in prose or code fences. Extraction is
best-effort and deterministic: strip fences, slice the first balanced object
or array, then attempt minimal repairs. Validation against strict Pydantic
schemas happens afterwards; this module only guarantees *parseable* JSON.
"""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


def _strip_fences(text: str) -> str:
    match = _FENCE_RE.search(text)
    if match:
        return match.group(1)
    return text


def _balanced_slice(text: str) -> str | None:
    """Return the first balanced {...} or [...] snippet, ignoring strings."""

    opener = None
    closer = None
    for index, char in enumerate(text):
        if char in "{[":
            opener, closer = char, "}" if char == "{" else "]"
            start = index
            break
    if opener is None:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
            if depth == 0 and char == closer:
                return text[start : index + 1]
    return None


def _repair(text: str) -> str:
    repaired = re.sub(r",\s*([}\]])", r"\1", text)  # trailing commas
    repaired = repaired.replace("\u201c", '"').replace("\u201d", '"')
    repaired = repaired.replace("\u2018", "'").replace("\u2019", "'")
    return repaired


def extract_json(text: str) -> Any:
    """Parse the first JSON object/array found in ``text``; raises ValueError."""

    if not text or not text.strip():
        raise ValueError("empty LLM response")
    candidates = [text.strip()]
    fenced = _strip_fences(text)
    candidates.insert(0, fenced.strip())
    sliced = _balanced_slice(fenced)
    if sliced:
        candidates.append(sliced)

    for candidate in candidates:
        for attempt in (candidate, _repair(candidate)):
            try:
                return json.loads(attempt)
            except json.JSONDecodeError:
                continue
    raise ValueError("no valid JSON found in LLM response")
