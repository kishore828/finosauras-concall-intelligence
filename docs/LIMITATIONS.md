# Known Limitations

Honest operational and environment boundaries of the delivered system.

## 1. Docker Engine execution unverified on host

`docker` is not installed on the verification laptop (`docker: command not found`). `docker-compose.yml`, `backend/Dockerfile`, and `frontend/Dockerfile` were statically verified (YAML parsing, service dependency wiring, healthchecks, non-root execution, environment propagation) and natively emulated (full Python virtualenv setup, Alembic migrations, `celery worker`, `celery beat`, `uvicorn`, and `npm run build` standalone Next.js server). `docker compose up --build` must be run on a machine with Docker Engine / Docker Desktop to verify container networking directly.

## 2. Tesseract OCR binary absent on host

The OCR extraction fallback (`app/extract/ocr.py`) runs **before** `verify_transcript()` (verified in regression tests with a mocked OCR extractor), cleanly marking zero-text PDFs as `NEEDS_OCR` when `tesseract` is missing rather than misclassifying them as `NOT_A_TRANSCRIPT`. Because `tesseract` is not installed on the Mac host, live `tesseract` binary execution (`test_ocr_fallback_on_image_pdf`) was skipped in `pytest`; the Docker image installs `tesseract-ocr` explicitly via `apt-get`.

## 3. BSE XBRL enrichment disabled by default

`bse.py` captures `XML_NAME` when present, and XBRL parsing hooks exist, but `XBRL_ENABLED=false` remains default because live BSE earnings-call announcements rarely include machine-readable transcript XBRL files; quarter and call date extraction instead combines announcement subjects, `DT_TM` / `EXCHDISSEM` timestamps, and cover-page PDF fallback (`parse_quarter_label` / `parse_call_date`).

## 4. Heuristic speaker-role attribution

Management vs. moderator vs. analyst role detection uses regex and structural heuristics (`speakers.py`). Unusual transcript layouts can occasionally misclassify a speaker label, though summarized points quote speaker names directly from transcript context.

## 5. Audio-only filings are tracked, not transcribed

Announcements containing only audio/video recording links (`is_audio_only`) transition cleanly to `AUDIO_ONLY` / `AWAITING_TRANSCRIPT` or `NOT_A_TRANSCRIPT` once checked, and appear in the Filings UI. Automated Speech Recognition (ASR) is intentionally out of scope.

## 6. Single-process exchange rate limiting

The politeness limiter (`app/ingest/http.py`) operates per host in memory. Running multiple Celery worker containers concurrently would multiply aggregate request rates toward NSE/BSE; multi-container deployments should move rate-limiting counters into Redis.

## 7. Event delivery semantics (at-most-once live pub/sub)

`summary.created` and `filing.state` events are published **strictly after database commit** (`commit_and_publish()`) via Redis Pub/Sub to `/ws/events` (and `/api/v1/events/stream`). This guarantees consumers never receive uncommitted or rolled-back false positives, but Redis Pub/Sub does not replay missed messages if a client disconnects mid-flight; disconnected dashboard clients automatically re-fetch REST snapshots (`mutate` in `useEvents.ts`) upon reconnect.

## 8. Residual SSRF DNS-rebinding window

`DownloadService` validates scheme (`https` only), rejects embedded URL credentials, enforces optional host allowlists, checks DNS resolution against private/loopback/reserved IP ranges before connecting, and verifies `%PDF-` magic headers plus byte limits. A theoretical time-of-check/time-of-use DNS-rebinding window remains unless HTTP connections pin resolved sockets inside a custom `httpx` transport.
