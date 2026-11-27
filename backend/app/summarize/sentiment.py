"""Management tone/sentiment scoring (bonus).

A small finance-oriented lexicon provides a deterministic tone score over
management speech; it is used as a fallback and sanity check alongside the
LLM's own sentiment classification.
"""

from __future__ import annotations

import re

_POSITIVE_STEMS = (
    "strong", "growth", "record", "outperform", "beat", "robust", "healthy",
    "improve", "improv", "gain", "momentum", "confident", "confidence",
    "accelerat", "expand", "expansion", "resilient", "tailwind",
    "higher", "leader", "success", "profitable", "double-digit", "best",
)
_NEGATIVE_STEMS = (
    "weak", "declin", "pressure", "pressured", "headwind", "challeng",
    "slow", "soft", "lower", "missed", "cautious", "uncertain", "risk",
    "deteriorat", "adverse", "shortfall", "constrain", "drag", "volatil",
    "down",
)

_WORD_RE = re.compile(r"[a-zA-Z]+(?:[-'][a-zA-Z]+)?")
_NEGATION_RE = re.compile(
    r"\b(not|no|never|hardly|barely|isn't|aren't|won't|don't|doesn't|didn't)\b", re.IGNORECASE
)


def _word_hit(word: str) -> int:
    for stem in _NEGATIVE_STEMS:
        if word.startswith(stem):
            return -1
    for stem in _POSITIVE_STEMS:
        if word.startswith(stem):
            return 1
    return 0


def lexicon_tone(text: str) -> tuple[float, str]:
    """Return (score in [-1, 1], label) for a management text block."""

    words = [word.lower() for word in _WORD_RE.findall(text)]
    score = 0
    for index, word in enumerate(words):
        hit = _word_hit(word)
        if hit == 0:
            continue
        window = " ".join(words[max(0, index - 3) : index])
        if _NEGATION_RE.search(window):
            hit = -hit
        score += hit
    total = len(words) or 1
    normalized = max(-1.0, min(1.0, score / max(12, total / 40)))
    if normalized > 0.15:
        label = "positive"
    elif normalized < -0.15:
        label = "negative"
    else:
        label = "neutral"
    return round(normalized, 3), label
