# Test Report — Verified Execution Record

**Latest Full Run:** 2026-11-27  
**Host Environment:** macOS Darwin 25.6.0 (`arm64`, Apple M1, 8 GB RAM), Python `3.12.14`, Node `v20.18.0`, `npm 10.8.2`, Chrome `158.0.8127.37`.

All results below were directly executed and observed after the final edits. Nothing is fabricated or extrapolated.

---

## 1. Verification Summary

| Suite / Check | Result | Notes |
| --- | --- | --- |
| Backend `pytest -v` (SQLite + `redislite`) | **`113 passed, 2 skipped`** (`22.34s`, `115` collected) | Skips only for absent host binaries (`tesseract`, unset `TEST_POSTGRES_URL`) |
| Backend `mypy app` | **`0` errors across `66` source files** | Clean static type check |
| PostgreSQL parity (`tests/test_db_dedup.py` via `pgserver`) | **`6 passed`** (`0.63s`) | Verified on PostgreSQL 15.19 + Alembic `0001 -> 0002` |
| Frontend `npm run typecheck` | **`0` errors** | Strict TypeScript check (`tsc --noEmit`) |
| Frontend `npm run build` | **Passed** (`exit 0`, `7` routes built) | Standalone Next.js production build on Node `v20.18.0` |
| Frontend `npm audit --omit=dev` | **`0` vulnerabilities** | Clean production dependency tree |
| Live NSE/BSE Exchanges (`10` watchlist companies) | **Verified live (`10/10` HTTP 200, SHA-256 matched)** | Captured in `docs/evidence/live_ingestion/live_exchange_snapshot.json` |
| Unattended End-to-End Acceptance | **Passed** (`e2e_acceptance_report.json`) | Live Beat poll → Wipro Q2 FY27 → PostgreSQL → `/ws/events` → `0` UI errors |

---

## 2. Backend Automated Test Suite (`pytest`)

Command executed after final backend edit:
```bash
cd backend && .venv/bin/pytest -v
```
Result: **`113 passed, 2 skipped, 8 warnings in 22.34s`** (`115` collected).

Exact skips (external host prerequisites absent):
1. `tests/test_chunking_ocr.py::test_ocr_fallback_on_image_pdf`: `tesseract binary not installed` (OCR pre-verification pipeline ordering is verified by `tests/test_regression_fixes.py::test_ocr_runs_before_verify_transcript`).
2. `tests/test_db_dedup.py::test_models_work_on_real_postgres`: `TEST_POSTGRES_URL not set` in the standalone SQLite invocation; executed separately against live `pgserver` below.

### Coverage by Module

| Area | File | Verified Behavior |
| --- | --- | --- |
| API & SSE | `tests/test_api.py` | Health, companies, filings, summaries, documents, stats, security headers, OpenAPI, 422 validation, SSE stream (`13` tests) |
| Chunking & OCR | `tests/test_chunking_ocr.py` | Budget packing, page attribution, paragraph splitting, QA labeling, plain-text fallback (`6` passed, `1` skipped) |
| Classification | `tests/test_classify.py` | Transcript vs intimation vs audio-only vs negative noise (`7` tests) |
| DB & Dedup | `tests/test_db_dedup.py` | Unique constraints, cross-exchange dedup, SHA-256 storage (`5` SQLite / **`6` PostgreSQL** via `pgserver`) |
| SSRF & Download | `tests/test_download.py` | Global IP guard, loopback/private rejection, scheme/credential checks, allowlist, size/PDF validation (`9` tests) |
| Event Bus | `tests/test_events.py` | Publish/subscribe fanout & queue lifecycle (`2` tests) |
| HTTP Client | `tests/test_http_client.py` | 429/Retry-After, exhaustion, 403 `ExchangeBlockedError`, malformed JSON, byte limit (`5` tests) |
| LLM Layer | `tests/test_llm.py` | JSON fence/repair extraction, OpenAI-compatible retry/401/empty handling, scripted `z-ai` CLI (`11` tests) |
| Metadata Dates | `tests/test_metadata.py` | Quarter math, publication-date vs call-date isolation, numeric/text formats (`8` tests) |
| NSE/BSE Parsers | `tests/test_nse_bse_parsers.py` | Official NSE/BSE JSON payload parsing, IST timezone, scrip codes, `ROWCNT` pagination (`4` tests) |
| PDF Extraction | `tests/test_pdf_extraction.py` | Page extraction, repeated headers, multi-column ordering, speaker turns, verification (`8` tests) |
| Pipeline E2E | `tests/test_pipeline_e2e.py` | End-to-end pipeline, terminal idempotence, duplicate content detection (`3` tests) |
| Regression Fixes | `tests/test_regression_fixes.py` | Canonical `/ws/events` + full `summary.created`, rollback event suppression, retry recovery, pre-verify OCR, real NSE/BSE classification, dedup revisions, grounding numeric/stopword guards, `API_TOKEN` auth, `dispatch_due` exhausted/active jobs, null-item sanitization (`11` tests) |
| Schema & Grounding | `tests/test_summarize.py` | Strict Pydantic v1.1 schema, evidence match, number boundary check, forward-looking checks, merge, Markdown, sentiment (`13` tests) |
| Celery Worker / Redis | `tests/test_worker.py` | Real `redislite` TCP server + Celery subprocess broker round trip, Redis worker heartbeat, stale-filing reconciliation (`3` tests) |

---

## 3. PostgreSQL & Migration Parity

```bash
# Executed via embedded pgserver (PostgreSQL 15.19) with TEST_POSTGRES_URL set
TEST_POSTGRES_URL=postgresql+asyncpg://... .venv/bin/pytest tests/test_db_dedup.py -v
```
- `tests/test_db_dedup.py`: **`6 passed in 0.63s`** (including `test_models_work_on_real_postgres`).
- Alembic migrations `0001 -> 0002` applied cleanly on live PostgreSQL during the end-to-end acceptance run.

---

## 4. Static Analysis, CLI & Frontend Verification

- **Mypy**: `backend/.venv/bin/mypy app` → **`Success: no issues found in 66 source files`**.
- **Ruff**: Clean on all modified files (`app/summarize/pipeline.py`, `tests/test_regression_fixes.py`). `ruff check app` reports `18` pre-existing warnings (`S101`, `S311`, `ASYNC240`, `SIM103`, `RET504`, `S105`) in untouched legacy modules.
- **Samples Importer CLI**:
  - Run 1 (`import-samples --samples-dir ../samples` on clean migrated SQLite DB): `{"imported": 8, "skipped": 0}`
  - Run 2 (repeat idempotency check): `{"imported": 0, "skipped": 8}`
- **Docker Compose Static Check**: `yaml.safe_load(open("docker-compose.yml"))` → services `['postgres', 'redis', 'api', 'worker', 'beat', 'frontend']` valid YAML.
- **Frontend (`frontend/`)**:
  - `npm run typecheck` (`tsc --noEmit`) → **`0` errors**.
  - `npm run build` (`next build`, standalone output) → **`exit 0`**, 7 routes compiled (`/`, `/announcements`, `/companies`, `/companies/[id]`, `/filings`, `/filings/[id]`, `/jobs`).
  - `npm audit --omit=dev` → **`found 0 vulnerabilities`**.

---

## 5. Live Exchange Verification (`docs/evidence/live_ingestion/live_exchange_snapshot.json`)

Executed against live `www.nseindia.com` and `api.bseindia.com` (60-day lookback window across all `10` companies in `config/watchlist.yaml`):
- **All `10/10` companies** returned HTTP `200` on both NSE and BSE, matched at least 1 real transcript on each exchange, downloaded the PDF from both `nsearchives.nseindia.com` and `www.bseindia.com/xml-data/corpfiling/AttachLive|AttachHis/`, and matched identically on SHA-256 (`cross_exchange_sha256_match: true` for `10/10` companies).

---

## 6. Real Unattended End-to-End Acceptance (`docs/evidence/e2e_acceptance_report.json`)

Full local production stack (`pgserver` PostgreSQL + `redislite` Redis + Celery `--pool=threads` worker + Celery Beat + Uvicorn API + Next.js production server) executed with `LLM_PROVIDER=openai_compatible` (`gemini-3.5-flash-lite`) and an independent WebSocket consumer connected to `ws://127.0.0.1:8000/ws/events`:

1. Beat automatically triggered live NSE + BSE poll (`55` announcements scanned, `4` Wipro transcript candidates queued).
2. Filing #1 (`Wipro_Secretarial_16102026163132_SEIntimation16102026.pdf`, `473,402` bytes) downloaded, extracted (`16` pages, `6,505` words, `14` speakers via `pymupdf`), backfilled `Q2 FY27` and `2026-10-15`, summarized (`gemini-3.5-flash-lite`, `10` `key_metrics`), persisted, and broadcast `summary.created` (`event_id: 7d3ba95526534943ae88a07920053d63`) **64.1s** after WebSocket connect (`94.57s` total wall time).
3. Audio/video link announcement cleanly stopped at `not_a_transcript`; identical BSE copies stopped at `duplicate`.
4. Headless Chrome captured all `6` screenshots (`docs/screenshots/{dashboard,companies,filings,filing_detail,dashboard_mobile,dashboard_tablet}.png`) with **`console_errors: []`** and **`failed_api_requests: []`**.
5. API process was terminated and restarted; PostgreSQL retained `state == "summarized"`, and a manual repoll reported `{"filings_created": 0, "duplicates": 4, "errors": []}`.

---

## 7. Explicitly Not Executed on Host

- `docker compose up --build`: `docker` daemon is not installed on this Mac (`docker: command not found`).
- Live Tesseract execution on scanned image PDFs: `tesseract` binary is not installed on this Mac (tested instead via mocked OCR availability for pre-verification pipeline ordering).
