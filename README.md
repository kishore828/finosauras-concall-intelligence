# Finosauras — Concall Intelligence

An automated, production-hardened earnings-call transcript intelligence pipeline for Indian equities (**NSE & BSE**). It continuously monitors corporate announcement feeds for tracked companies, identifies transcript filings, downloads and deduplicates PDFs, extracts speaker-attributed text (with OCR fallback), generates strictly grounded structured JSON and Markdown summaries via any OpenAI-compatible LLM, and broadcasts completed summaries in real time over **WebSocket (`/ws/events`)**, **SSE**, **REST API**, and a **Next.js 16 dashboard**.

> Documentation: [REQUIREMENTS.md](REQUIREMENTS.md) · [API & WebSocket Spec](docs/API.md) · [Summary Quality Report](docs/SUMMARY_QUALITY_REPORT.md) · [Test Report](docs/TEST_REPORT.md) · [Security Report](docs/SECURITY_REPORT.md) · [Limitations](docs/LIMITATIONS.md)

---

## 1. Architecture Overview

```text
NSE India API ──┐
                ├──▶ Classify & Match Watchlist ──▶ Durable Filing + Job (PostgreSQL)
BSE India API ──┘                                            │
                                                             ▼
Next.js UI ◀── WebSocket /ws/events + SSE ◀── Post-Commit EventBus (Redis Pub/Sub)
    ▲                                                        ▲
    │ REST (/api/v1/*)                                       │ Transactional Persist
    └────────────── FastAPI API Server ◀──── Grounding & Validation (Summary v1.1)
                                                             ▲
                                                             │ Map → Deterministic Merge → Reduce
                     PDF Download (SSRF-guarded + SHA-256) ──▶ Layout Extract + OCR → Chunk
```

**Core stack:** Python `3.12`, FastAPI, SQLAlchemy `2.x` async, Alembic (`0001`, `0002`), PostgreSQL (`15/16`, plus SQLite dev/test fallback), Redis, Celery (`worker --pool=threads` + `beat`), PyMuPDF, Tesseract OCR fallback, OpenAI-compatible HTTP LLM client (`openai_compatible` or sandbox `zai_cli`), Next.js `16`, TypeScript, Tailwind CSS `v4`.

---

## 2. Quick Start — Docker Compose (Recommended for Reviewers)

Docker startup runs all 6 services (`postgres`, `redis`, `api`, `worker`, `beat`, `frontend`):

```bash
cp .env.example .env
# Edit .env and set your OpenAI-compatible LLM credentials:
# LLM_PROVIDER=openai_compatible
# LLM_BASE_URL=https://api.openai.com/v1          # or Gemini / OpenRouter / Groq OpenAI endpoint
# LLM_API_KEY=<your-api-key>
# LLM_MODEL=gpt-4o-mini                            # or gemini-2.5-flash-lite, etc.

docker compose up -d --build
```

- Dashboard UI: `http://localhost:3000`
- FastAPI Swagger / OpenAPI docs: `http://localhost:8000/docs`
- Health / Readiness check: `http://localhost:8000/api/v1/health/ready`
- Canonical WebSocket stream: `ws://localhost:8000/ws/events`

To load the 8 bundled real Q2 FY27 company samples immediately into your database:

```bash
docker compose exec api python -m app.cli import-samples --samples-dir /app/samples
```

> Note: `docker compose up` was validated statically and via native service builds (`docker` CLI was absent on the macOS verification laptop — see `docs/LIMITATIONS.md`).

---

## 3. Quick Start — Native macOS / Local Development

Verified on macOS (`arm64`, Python `3.12.14`, Node `v20.18.0`):

```bash
# 1. Backend environment
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Configure DB (PostgreSQL recommended; SQLite works locally for quick runs)
export DATABASE_URL="sqlite+aiosqlite:///./data/concall.db"
export WATCHLIST_PATH="../config/watchlist.yaml"
export REDIS_URL="redis://localhost:6379/0"
export LLM_PROVIDER="openai_compatible"
export LLM_BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai"
export LLM_API_KEY="<your-key>"
export LLM_MODEL="gemini-2.5-flash-lite"

.venv/bin/alembic upgrade head

# Optional: import bundled 8-company real Q2 FY27 sample dataset
.venv/bin/python -m app.cli import-samples --samples-dir ../samples

# 2. Run API, Worker, and Beat in separate terminals
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
.venv/bin/celery -A app.worker.celery_app worker --pool=threads -c 2 -Q concall
.venv/bin/celery -A app.worker.celery_app beat --loglevel=info

# 3. Frontend UI (in frontend/)
cd ../frontend
npm ci
npm run build
BACKEND_URL=http://127.0.0.1:8000 npm run start
```

Wait for `GET http://127.0.0.1:8000/api/v1/health/ready` → `{"status": "ready", ...}`.

---

## 4. Environment Variables & Credentials

No NSE or BSE credentials are required — exchange adapters use public corporate announcement APIs with proper browser session priming and host politeness rate limits. **Only an OpenAI-compatible LLM key is needed for live AI summarization:**

- `LLM_PROVIDER`: `openai_compatible` (production/reviewer default), `zai_cli` (optional cloud-sandbox CLI), or `none` (extraction-only).
- `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`
- `API_TOKEN` (optional Bearer auth token guarding mutating endpoints `POST /api/v1/ingest/*`)
- `WS_REQUIRE_AUTH` (optional `?token=` / `Authorization: Bearer` enforcement on `/ws/events` and `/api/v1/events/stream` when `API_TOKEN` is set)
- See `.env.example` for all 30+ configuration knobs (`POLL_INTERVAL_SECONDS`, `POLL_LOOKBACK_HOURS`, `MAX_PDF_BYTES`, `LLM_MAX_CONCURRENCY`, `RETRY_BASE_SECONDS`, etc.). Never commit `.env` or API keys.

---

## 5. CLI Operations & Exchange Verification

Run inside `backend/` using `.venv/bin/python -m app.cli <command>`:

- `probe-exchanges`: Verify live HTTP 200 reachability to `www.nseindia.com` and `api.bseindia.com` and inspect sample record counts.
- `poll-once [--hours 48]`: Execute one immediate NSE + BSE poll cycle.
- `ingest-file <pdf_path> --company "..." [--quarter "Q2 FY27"]`: Run the full extraction + summarization pipeline on a local PDF.
- `backfill --symbol WIPRO --days 30`: Pull historical exchange announcements on demand.
- `import-samples [--samples-dir ../samples]`: Idempotently seed all bundled sample PDFs, transcripts, and structured summaries into the DB.
- `run-worker-recovery`: Invoke `dispatch_due()` recovery sweep manually.

---

## 6. REST API, WebSocket & Schema Design

- **Canonical WebSocket:** `ws://<host>:8000/ws/events` (and `wss://` behind TLS). Automatically emits `connected`, `keepalive` (`25s`), `filing.state`, and post-commit `summary.created`.
- **SSE Stream:** `GET /api/v1/events/stream`.
- **Post-Commit `summary.created` Payload:** Published strictly after `session.commit()` via Redis Pub/Sub (`commit_and_publish()`); includes `event_id`, `type`, `schema_version` (`1.1`), UTC `ts`, `filing_id`, and `data` (`summary_id`, `company` `{id, name, nse_symbol, bse_code}`, `quarter`, `source_exchange`, `source_url`, and complete validated `summary` JSON).
- **Schema v1.1 Rationale vs. Assignment Example:** Keeps every requested key (`company`, `scrip_code`, `nse_symbol`, `quarter`, `call_date`, `source`, `source_url`, `tldr`, `management_commentary`, `guidance`, `segment_performance`, `key_metrics`, `notable_qa`, `risks`) while adding `financial_performance`, `revenue_profitability`, `management_outlook`, `strategic_initiatives`, `management_sentiment`, `missing_fields`, per-item `evidence` + `page` grounding metadata, and a machine-auditable `grounding` report (`extra="forbid"`). See [docs/API.md](docs/API.md).

---

## 7. Bundled Real Sample Outputs (`samples/`)

8 real Q2 FY27 transcripts across 6 sectors (`transcript.pdf`, `transcript.txt`, `summary.json`, `summary.md`, `source.json`), all validated under v1.1 schema with `0` failed chunks (`6` regenerated with `gemini-3.5-flash-lite`, `2` clean existing `zai-cli` baselines — see `docs/SUMMARY_QUALITY_REPORT.md`):

- **IT:** `wipro`, `hcltech`, `techmahindra`
- **Banking:** `icici_bank`
- **Pharma:** `sunpharma`
- **Auto:** `maruti_suzuki`
- **Cement:** `ultratech_cement`
- **Chemicals / Consumer:** `pidilite`

Additionally, live NSE + BSE discovery & SHA-256 parity was verified across all `10/10` companies in `config/watchlist.yaml` (`docs/evidence/live_ingestion/live_exchange_snapshot.json`).

---

## 8. Key Design Decisions & Trade-Offs

1. **Deterministic Map → Code Merge → Final Reduce:** Chunk extractions are merged deterministically in Python rather than via a second synthesis prompt, avoiding telephone-game number drift; final assembly constructs TL;DR, sentiment, and missing fields before grounding re-verifies quotes and numbers.
2. **Evidence + Whole-Number Grounding (`grounding.py`):** Numbers must match at token boundaries (`5%` never falsely matches `1500` or `5.2`), quotes match on non-stopword content tokens, page-number slips auto-correct to where the quote appears, and unverified numeric metrics are dropped loudly.
3. **PostgreSQL Durable State & Non-Terminal `RETRY_WAIT`:** Transient network/LLM 429/5xx failures transition to `RETRY_WAIT` with bounded exponential backoff + jitter + `Retry-After` and scheduled `dispatch_due()` recovery (`alembic` `0002`), while permanent states (`DUPLICATE`, `NOT_A_TRANSCRIPT`, `UNAVAILABLE`, `NEEDS_OCR`, `SUMMARIZED`) remain idempotent.
4. **Content-Addressed Storage & Dual Deduplication:** Identical PDFs across NSE & BSE are stored once (`data/documents/<aa>/<bb>/<sha256>.pdf`), deduplicated by `(company, quarter, call_date)`, SHA-256, and normalized extracted text hash while preserving distinct `call_date` events and `"Revised"` transcripts (`supersedes_filing_id`).

---

## 9. Testing & Verification

```bash
cd backend
.venv/bin/pytest -v         # 113 passed, 2 skipped (tesseract / TEST_POSTGRES_URL unset)
.venv/bin/mypy app          # 0 errors across 66 files

cd ../frontend
npm run typecheck           # 0 errors
npm run build               # Standalone Next.js production build (7 routes)
npm audit --omit=dev        # 0 vulnerabilities
```

See [docs/TEST_REPORT.md](docs/TEST_REPORT.md) for PostgreSQL `pgserver` parity (`6/6`), live exchange runs (`10/10`), and real unattended E2E acceptance evidence (`docs/evidence/e2e_acceptance_report.json` + 6 screenshots in `docs/screenshots/`).

---

## 10. What I Would Improve Next

1. Run `docker compose up --build` and `tesseract-ocr` integration tests in a Linux Docker CI runner (workflow template included at `.github/workflows/ci.yml`).
2. Move per-host NSE/BSE politeness rate limiting from process memory to Redis atomic token buckets for horizontal worker scaling.
3. Replace regex/heuristic speaker role attribution with a lightweight sequence classifier for ambiguous Indian-corporate transcript formatting.
4. Add user-facing dashboard authentication, custom watchlist editing via UI/API, and replay-buffered WebSocket sequencing via Redis Streams (`XADD`/`XREAD`) for zero-gap client reconnects.

---

## 11. Repository Structure

```text
finosauras/
├── backend/
│   ├── alembic/versions/      # 0001_initial.py, 0002_pipeline_hardening.py
│   ├── app/
│   │   ├── api/               # REST routes, ws.py (/ws/events + SSE)
│   │   ├── core/              # config, errors, logging, security
│   │   ├── db/                # async SQLAlchemy models & session management
│   │   ├── extract/           # PyMuPDF text, cleaning, speaker turns, chunking, OCR
│   │   ├── ingest/            # NSE/BSE adapters, classify, metadata, SSRF download
│   │   ├── llm/               # OpenAI-compatible & z-ai providers, JSON repair
│   │   ├── pipeline/          # state machine runner, Redis EventBus, dispatch
│   │   ├── schemas/           # strict SummaryPayload v1.1 & REST schemas
│   │   ├── summarize/         # prompts v1.2, grounding, merge, pipeline
│   │   ├── worker/            # Celery app & tasks (poll, process, dispatch_due)
│   │   └── cli.py             # CLI commands (probe-exchanges, import-samples, ...)
│   └── tests/                 # 14 test suites (115 tests)
├── frontend/                  # Next.js 16 + TS + Tailwind dashboard
├── config/watchlist.yaml      # 10 tracked NSE/BSE companies
├── samples/                   # 8 real Q2 FY27 transcript & summary packages
├── docs/                      # Architecture, API, Quality, Security, Test & Audit docs
├── docker-compose.yml         # 6-service full stack definition
└── Makefile                   # Developer shortcuts
```
