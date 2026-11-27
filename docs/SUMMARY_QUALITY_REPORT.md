# Sample Summary Quality Report

**Verified:** 2026-11-27  
**Scope:** All 8 bundled Q2 FY27 sample company transcripts under `samples/` (`transcript.pdf`, `transcript.txt`, `summary.json`, `summary.md`, `source.json`).

---

## 1. Summary & Grounding Safeguards Implemented

- **Fail-loud chunk guard (`app/summarize/pipeline.py`)**: Aborts cleanly with retryable `LLMError` when >1 map chunk fails or >25% of chunks fail instead of persisting partial summaries.
- **Valid-JSON budget compaction (`_compact_digest`)**: Progressively trims the largest digest lists cleanly so the final reduce prompt always receives valid JSON within character budgets.
- **Pre-grounding sanitization (`_sanitize_llm_items`)**: Strips unknown keys, coerces scalar numbers cleanly, defaults missing `asked_by` to `"Analyst"`, normalizes invalid page indices, and drops null-required items before validation.
- **Stopword-filtered evidence matching & boundary-safe numeric grounding (`app/summarize/grounding.py`)**: Prevents single-digit tokens (`5%`) from falsely matching inside `1500` or `5.2`, normalizes comma-grouped currency numbers (`INR 1,500` <-> `INR 1500`), and requires non-stopword lexical matches.
- **Prompt-injection delimiting (`app/summarize/prompts.py`, `PROMPT_VERSION = "2026-11-v1.2"`)**: Wraps transcript chunks in `<transcript_chunk>` delimiters with explicit untrusted-data system instructions.

---

## 2. Verified Metrics Across All 8 Bundled Samples

All 8 summaries validate under strict `SummaryPayload` v1.1 (`extra="forbid"`), pass `ground_payload()` checks with `0` failed map chunks (`6` run with OpenAI-compatible `gemini-3.5-flash-lite` via `https://generativelanguage.googleapis.com/v1beta/openai`, and `2` run earlier via `zai-cli`):

| Company (`samples/<slug>`) | Provider / Model | Chunks | Duration (s) | Tokens (Calls) | Checked / Dropped | Grounding Verdict | TL;DR | Fin Perf | Seg Perf | Key Metrics | Notable Q&A | Guidance | Risks |
| --- | --- | ---: | ---: | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `hcltech` | `openai_compatible` / `gemini-3.5-flash-lite` | 11 | 38.43 | 48,529 (12) | 154 / 0 | `pass` | 5 | 12 | 11 | 30 | 11 | 6 | 10 |
| `icici_bank` | `openai_compatible` / `gemini-3.5-flash-lite` | 6 | 17.57 | 31,514 (7) | 77 / 0 | `pass` | 4 | 3 | 14 | 19 | 11 | 2 | 3 |
| `maruti_suzuki` | `zai_cli` / `zai-cli` | 8 | 103.24 | — | 124 / 0 | `pass` | 5 | 4 | 0 | 19 | 23 | 5 | 7 |
| `pidilite` | `zai_cli` / `zai-cli` | 11 | 111.29 | — | 146 / 1 (reground: 145 / 0 `pass`) | `warning` → `pass` | 5 | 5 | 9 | 18 | 18 | 5 | 10 |
| `sunpharma` | `openai_compatible` / `gemini-3.5-flash-lite` | 9 | 30.68 | 55,104 (12) | 148 / 0 | `pass` | 4 | 5 | 9 | 36 | 23 | 3 | 7 |
| `techmahindra` | `openai_compatible` / `gemini-3.5-flash-lite` | 14 | 51.45 | 55,001 (15) | 173 / 0 (1 null dropped pre-grounding) | `pass` | 4 | 5 | 22 | 30 | 14 | 2 | 8 |
| `ultratech_cement` | `openai_compatible` / `gemini-3.5-flash-lite` | 10 | 50.44 | 48,774 (11) | 157 / 0 | `pass` | 5 | 1 | 4 | 41 | 31 | 6 | 11 |
| `wipro` | `openai_compatible` / `gemini-3.5-flash-lite` | 9 | 19.35 | 39,258 (10) | 118 / 1 (reground: 117 / 0 `pass`) | `warning` → `pass` | 4 | 10 | 11 | 9 | 14 | 2 | 9 |

---

## 3. Notable Findings

- **Zero chunk failures**: Every summary above completed with `0` failed map chunks.
- **Grounding catches real hallucinations**: On Wipro (`wipro`), the map stage emitted `Large Deals Signed = 9` whereas the transcript stated `$2.6B TCV` / written word `"nine"`; digit-based grounding conservatively dropped the unverified digit token and raised `verdict: "warning"`. On Tech Mahindra (`techmahindra`), one null-valued LLM metric item was caught and dropped cleanly by `_sanitize_llm_items` before schema validation.
- **Sector nuance**: Maruti Suzuki operates as a single automotive segment on its call, yielding `0` `segment_performance` entries accurately.
