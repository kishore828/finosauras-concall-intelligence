# REQUIREMENTS.md — Requirement Traceability Matrix

Every requirement from `Assignment.pdf` and the engineering brief is tracked here using strict evidence-backed classification labels:

- **`VERIFIED LIVE`**: Tested against real live external APIs (NSE/BSE), live OpenAI-compatible LLM, live DB/Redis, and/or live headless browser.
- **`VERIFIED LOCAL`**: Executed in a local runtime (PostgreSQL `pgserver`, `redislite`, Celery subprocess, Uvicorn, Next.js build/server, Chrome CDP) with deterministic inputs or local fixtures.
- **`VERIFIED WITH FIXTURES`**: Proven by automated unit/integration tests using recorded/synthetic payloads or mocked providers.
- **`IMPLEMENTED BUT UNVERIFIED`**: Code and configuration are complete, but end-to-end execution of the exact host tool (e.g., Docker daemon or `tesseract` binary) was unavailable in this environment.
- **`BLOCKED EXTERNALLY`**: Blocked by an external dependency outside the codebase.
- **`NOT IMPLEMENTED`**: Intentionally out of scope or unbuilt.

---

## Part A — Original Assignment Requirements (`Assignment.pdf`)

| ID | Requirement | Classification | Evidence / Notes |
| --- | --- | --- | --- |
| A1.1 | End-to-end 4-stage pipeline: Watch & Ingest → Extract → Summarize → Serve & Stream | `VERIFIED LIVE` | Unattended E2E demo (`docs/evidence/e2e_acceptance_report.json`): live Beat poll → NSE PDF download → extraction → `gemini-3.5-flash-lite` summary → PostgreSQL → `/ws/events` → Next.js UI. |
| A1.2 | 5–10 NSE/BSE companies across multiple sectors | `VERIFIED LIVE` | `config/watchlist.yaml` has 10 companies across IT, Pharma, Auto, Cement, Banking, FMCG/Chemicals, Infrastructure; `10/10` matched live (`docs/evidence/live_ingestion/live_exchange_snapshot.json`); `8` full sample packages in `samples/`. |
| A1.3 | Fetch latest quarter concall transcripts (Q2 FY27) | `VERIFIED LIVE` | `10/10` matched live Q2 FY27 transcripts on both NSE & BSE (`cross_exchange_sha256_match: true`); Wipro Q2 FY27 downloaded & summarized unattended (`473,402` bytes). |
| A1.4 | Run transcripts through pipeline and produce structured summaries | `VERIFIED LIVE` | All `8` directories in `samples/` + live E2E Wipro run produce strict v1.1 `summary.json`, `summary.md`, `transcript.txt`, `source.json`. |
| A2.1–A2.4 | Separate NSE & BSE discovery, classification, headers/cookies, PDF downloads | `VERIFIED LIVE` | `nse.py`, `bse.py`, `classify.py`, `download.py` tested live on NSE/BSE HTTP `200` + `AttachLive`/`AttachHis` fallback + `tests/test_nse_bse_parsers.py` + `tests/test_classify.py`. |
| A2.5–A2.6 | Rate limiting, timeouts, bounded retries | `VERIFIED LOCAL` | `app/ingest/http.py` token-bucket pacing & `Retry-After`; `tests/test_http_client.py` + `tests/test_regression_fixes.py::test_retry_lifecycle_recovers_on_subsequent_attempt`. |
| A2.7 | Cross-exchange & content deduplication | `VERIFIED LIVE` | E2E demo deduplicated 2 BSE copies against NSE filing #1 (`filings_created: 0` on repoll); `tests/test_db_dedup.py` `6/6` on `pgserver` PostgreSQL. |
| A3.1–A3.4 | Layout/column extraction, header/footer cleaning, speaker turns | `VERIFIED LIVE` | Extracted `16` pages / `6,505` words / `14` speakers live in E2E; `8` real transcripts + `tests/test_pdf_extraction.py`. |
| A3.5 | Optional BSE XBRL metadata parsing | `IMPLEMENTED BUT UNVERIFIED` | `XML_NAME` captured in `bse.py`; `XBRL_ENABLED=false` by default (live transcripts use announcement + cover-page PDF parsing). |
| A3.6 | Bonus OCR fallback for scanned PDFs | `IMPLEMENTED BUT UNVERIFIED` | Pre-verification OCR flow verified via `test_ocr_runs_before_verify_transcript`; live `tesseract` binary absent on Mac host (`test_ocr_fallback_on_image_pdf` skipped; installed in `backend/Dockerfile`). |
| A4.1–A4.10 | LLM summary sections (TL;DR, commentary, outlook, segments, metrics, Q&A, risks) in JSON + Markdown | `VERIFIED LIVE` | Real `gemini-3.5-flash-lite` summaries for Wipro E2E + `6` regenerated samples (`2` `zai-cli` baselines validated v1.1); strict `SummaryPayload` (`extra="forbid"`) + Markdown renderer. |
| A4.11 | Strict grounding / no hallucination | `VERIFIED LIVE` | `app/summarize/grounding.py` (whole-number tokens, stopword evidence filter, page slip correction, dropped fabrication reporting) verified on all 8 samples & unit tests. |
| A4.12 | Long transcripts via speaker-aware chunking + map-reduce | `VERIFIED LIVE` | `build_chunks()` + map/deterministic-merge/reduce tested on 6–14 chunk transcripts (`techmahindra` 14 chunks, `ultratech_cement` 10 chunks, 0 chunk errors). |
| A4.13 | Schema extension documented | `VERIFIED LOCAL` | Extended fields (`evidence`, `page`, `grounding`, `management_sentiment`, `missing_fields`) documented in `docs/API.md` & `README.md`. |
| A5.1–A5.2 | Unattended continuous watcher & background processing | `VERIFIED LIVE` | Celery Beat + Celery Worker (`--pool=threads`) auto-polled live NSE/BSE and completed filing #1 without manual trigger (`docs/evidence/e2e_acceptance_report.json`). |
| A5.3 | UI to browse companies, filings, and summaries live | `VERIFIED LOCAL` | Next.js 16 dashboard + Chrome headless screenshots (`docs/screenshots/*.png`) with `console_errors: []`, `failed_api_requests: []`. |
| A5.4 | WebSocket feed delivering structured new summaries | `VERIFIED LIVE` | `ws://127.0.0.1:8000/ws/events` delivered post-commit `summary.created` containing complete validated `summary`, `company`, `quarter`, `source_exchange`, `source_url` (`64.1s`). |
| A6.1–A6.5 | Repo, README, one-command startup, ≥3 samples, limitations | `VERIFIED LOCAL` | Clean git repo (`main`), `8` real samples in `samples/`, `README.md`, `docs/LIMITATIONS.md`, `docker-compose.yml` (Docker execution itself unverified on Mac). |
| A7.1–A7.3 | Python modular pipeline, no committed secrets | `VERIFIED LOCAL` | Modular `backend/app/*` packages; `.env` excluded; secret hygiene scan `0` matches across repo & `docs/evidence/`. |
| A9.1 | Bonus content-addressed PDF caching | `VERIFIED LIVE` | `data/documents/<aa>/<bb>/<sha256>.pdf` stored once per SHA-256 (`tests/test_db_dedup.py` + E2E `documents_total: 2`). |
| A9.2 | Bonus management-tone / sentiment scoring | `VERIFIED LIVE` | `management_sentiment` (`overall`, `confidence`, `tone_score`, `rationale`) + lexicon fallback on all 8 samples & E2E. |
| A9.3 | Bonus audio-only announcement handling | `VERIFIED LIVE` | Classified audio-only intimation (`not_a_transcript` after verify / `audio_only` state tracking). ASR transcription (`NOT IMPLEMENTED` by design). |
| A9.4 | Bonus historical backfill mode | `VERIFIED LOCAL` | `POST /api/v1/ingest/backfill` + `python -m app.cli backfill` implemented and tested against SQLAlchemy pipeline. |

---

## Part B — Engineering Stack, Security, Reliability & Operations

| Area | Classification | Evidence / Notes |
| --- | --- | --- |
| FastAPI + Pydantic v2 + SQLAlchemy 2 Async + Alembic (`0001`, `0002`) | `VERIFIED LOCAL` | Tested on SQLite (`pytest`: `113 passed, 2 skipped`) and live PostgreSQL `pgserver` (`6/6` + `alembic upgrade head`). `mypy app`: `0/66` errors. |
| Next.js 16 + TypeScript + Tailwind 4 Dashboard | `VERIFIED LOCAL` | `tsc --noEmit` `0` errors; `npm run build` `7` routes built; `npm audit --omit=dev` `0` vulnerabilities; 6 desktop/tablet/mobile PNG screenshots verified. |
| Celery + Redis Worker, Scheduler & Crash Recovery | `VERIFIED LOCAL` | `tests/test_worker.py` `3/3` (real `redislite` + Celery subprocess) + `test_dispatch_due_skips_active_jobs_and_marks_exhausted` + live E2E Beat scheduling. |
| Retry State Machine (`RETRY_WAIT`, backoff + jitter + `Retry-After`) | `VERIFIED WITH FIXTURES` | `tests/test_regression_fixes.py::test_retry_lifecycle_recovers_on_subsequent_attempt` + `test_dispatch_due_skips_active_jobs_and_marks_exhausted`. |
| SSRF, File-Size & Upload Guards, Security Headers, Optional `API_TOKEN` | `VERIFIED WITH FIXTURES` | `tests/test_download.py` (`9/9`), `tests/test_api.py` (`test_security_headers_present`), `tests/test_regression_fixes.py::test_api_token_guards_ingest_endpoints`. |
| Docker Compose Multi-Service Stack | `IMPLEMENTED BUT UNVERIFIED` | `docker-compose.yml` YAML valid (`6` services), healthchecks & env propagation audited; native build steps verified, `docker compose up` not run (no Docker daemon on host). |
| Automated ASR for Audio-Only Filings | `NOT IMPLEMENTED` | Explicitly out of scope (only announcement detection and status tracking implemented). |
| Multi-Process Distributed Rate Limiter | `NOT IMPLEMENTED` | Currently in-process per host; documented in `docs/LIMITATIONS.md` as future Redis enhancement. |
