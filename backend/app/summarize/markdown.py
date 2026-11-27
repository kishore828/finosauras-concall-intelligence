"""Markdown rendering for summaries (human-readable deliverable)."""

from __future__ import annotations

import datetime as dt
from typing import Any


def _bullets(items: list[dict], *, point_key: str = "point") -> list[str]:
    lines = []
    for item in items:
        page = item.get("page")
        suffix = f" *(p. {page})*" if isinstance(page, int) else ""
        lines.append(f"- {item.get(point_key, '').strip()}{suffix}")
    return lines


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "| " + " | ".join(headers) + " |"
    divider = "|" + "|".join(" --- " for _ in headers) + "|"
    body = "\n".join("| " + " | ".join(cell or "" for cell in row) + " |" for row in rows)
    return "\n".join([head, divider, body])


def render_markdown(payload: dict[str, Any]) -> str:
    """Render a validated summary payload (dict form) as clean Markdown."""

    title = f"# {payload.get('company', 'Company')} — {payload.get('quarter', '')} Earnings Call Summary"
    meta_rows = [
        ["Quarter", payload.get("quarter", "—")],
        ["Call date", payload.get("call_date") or "—"],
        ["NSE symbol", payload.get("nse_symbol") or "—"],
        ["BSE code", payload.get("bse_code") or payload.get("scrip_code") or "—"],
        ["Source", payload.get("source", "—")],
    ]
    if payload.get("source_url"):
        meta_rows.append(["Source URL", payload["source_url"]])
    parts: list[str] = [title, "", _table(["Field", "Value"], meta_rows), ""]

    tldr = payload.get("tldr") or []
    if tldr:
        parts += ["## TL;DR", ""]
        parts += _bullets(tldr) + [""]

    sections: list[tuple[str, str, list[dict]]] = [
        ("Key Business Developments", "key_developments", payload.get("key_developments") or []),
        ("Management Commentary", "management_commentary", payload.get("management_commentary") or []),
        ("Financial Performance", "financial_performance", payload.get("financial_performance") or []),
        ("Revenue & Profitability", "revenue_profitability", payload.get("revenue_profitability") or []),
        ("Management Outlook", "management_outlook", payload.get("management_outlook") or []),
        ("Risks & Concerns", "risks", payload.get("risks") or []),
        ("Strategic Initiatives", "strategic_initiatives", payload.get("strategic_initiatives") or []),
    ]
    for heading, key, items in sections:
        if not items:
            continue
        parts += [f"## {heading}", ""]
        if key == "management_commentary":
            for item in items:
                speaker = item.get("speaker") or "Management"
                tone = f" *(tone: {item['tone']})*" if item.get("tone") else ""
                page = f" *(p. {item['page']})*" if isinstance(item.get("page"), int) else ""
                parts.append(f"- **{speaker}**{tone}{page}: {item.get('point', '').strip()}")
        else:
            parts += _bullets(items)
        parts.append("")

    metrics = payload.get("key_metrics") or []
    if metrics:
        parts += [
            "## Key Metrics",
            "",
            _table(
                ["Metric", "Value", "YoY", "Period", "Context"],
                [
                    [
                        str(m.get("metric", "")),
                        str(m.get("value", "")),
                        str(m.get("change_yoy") or "—"),
                        str(m.get("period") or "—"),
                        str(m.get("context") or ""),
                    ]
                    for m in metrics
                ],
            ),
            "",
        ]

    segments = payload.get("segment_performance") or []
    if segments:
        parts += [
            "## Segment Performance",
            "",
            _table(
                ["Segment", "Notes"],
                [[str(s.get("segment", "")), str(s.get("notes", ""))] for s in segments],
            ),
            "",
        ]

    guidance = payload.get("guidance") or []
    if guidance:
        parts += ["## Guidance (forward-looking)", ""]
        for item in guidance:
            area = f" **[{item['area']}]**" if item.get("area") else ""
            timeline = f" *(timeline: {item['timeline']})*" if item.get("timeline") else ""
            page = f" *(p. {item['page']})*" if isinstance(item.get("page"), int) else ""
            parts.append(f"- {area}{item.get('point', '').strip()}{timeline}{page}")
        parts.append("")

    qa = payload.get("notable_qa") or []
    if qa:
        parts += ["## Notable Analyst Q&A", ""]
        for item in qa:
            asked = item.get("asked_by") or "Analyst"
            role = f" ({item['asked_by_role']})" if item.get("asked_by_role") else ""
            topic = f" *[{item['topic']}]*" if item.get("topic") else ""
            parts.append(f"**Q — {asked}{role}**{topic}: {item.get('question', '').strip()}")
            parts.append("")
            parts.append(f"**A:** {item.get('answer', '').strip()}")
            parts.append("")

    sentiment = payload.get("management_sentiment") or {}
    if sentiment:
        parts += [
            "## Management Tone",
            "",
            f"- Overall: **{sentiment.get('overall', 'neutral')}** "
            f"(confidence {sentiment.get('confidence', 'n/a')}) — {sentiment.get('rationale', '')}",
            "",
        ]

    missing = payload.get("missing_fields") or []
    if missing:
        parts += [
            "## Information Gaps",
            "",
            f"- Not present in the transcript: {', '.join(missing)}",
            "",
        ]

    grounding = payload.get("grounding") or {}
    processing = payload.get("processing") or {}
    footer_bits = [
        f"schema v{payload.get('schema_version', '1.1')}",
        f"model: {processing.get('model') or 'n/a'} ({processing.get('provider') or 'n/a'})",
        f"prompt: {processing.get('prompt_version')}",
        f"grounding: {grounding.get('verdict', 'n/a')}"
        + (f" ({grounding.get('points_dropped')} items dropped)" if grounding.get("points_dropped") else ""),
        f"generated: {dt.datetime.now(dt.UTC).strftime('%Y-%m-%d %H:%M UTC')}",
    ]
    parts += ["---", "", "* " + " · ".join(footer_bits), ""]
    return "\n".join(parts)
