# Security Audit Report

**Audit Date:** 2026-11-27  
**Scope:** Backend (`backend/app`), Frontend (`frontend/src`), Infrastructure (`docker-compose.yml`, Dockerfiles, `.env.example`), and Git history.

## 1. Summary of Checks Performed

| Check Category | Method | Result |
| --- | --- | --- |
| Secrets in repository / Git history | Inspected `.gitignore`, `.env.example`, `git log` / `git diff`, static grep for keys/tokens | Clean — zero committed secrets, `.env` ignored, `LLM_API_KEY` marked `repr=False` |
| SQL Injection | Reviewed all SQLAlchemy queries (`backend/app/`) | Clean — parameterized ORM queries only; zero raw `f-string` SQL execution |
| SSRF & Document Download | Reviewed `core/security.py` & `ingest/download.py` + `tests/test_download.py` | Guarded — HTTPS-only (unless `ALLOW_PRIVATE_HOSTS=true`), embedded credential rejection, optional host allowlist, per-hop redirect re-validation (max 3), DNS resolution check rejecting loopback/private/link-local/multicast IPs, 60 MB size cap, `%PDF-` magic byte verification |
| Path Traversal & Filenames | Reviewed `api/routes/documents.py` & `api/routes/filings.py` | Guarded — `/documents/{sha256}` strictly enforces `^[a-f0-9]{64}$`; content-addressed storage paths derived strictly from SHA-256 hex digest |
| XSS & Output Rendering | Reviewed `frontend/src/` | Clean — React JSX auto-escaping; zero `dangerouslySetInnerHTML`, `eval`, or raw HTML injection |
| Prompt Injection | Reviewed `summarize/prompts.py` & `summarize/grounding.py` | Mitigated — transcript text wrapped in `<transcript_chunk>` tags with explicit untrusted-data system instructions, strict `extra="forbid"` Pydantic schema validation, and post-LLM grounding verification |
| XML / XXE | Reviewed codebase for XML/XBRL parsers | Low surface — `XBRL_ENABLED=false` by default; no `xml.etree` / `lxml` / `minidom` usage active |
| API & WebSocket Auth | Reviewed `api/deps.py`, `api/routes/ingest.py`, `api/ws.py` | Mutating `/api/v1/ingest/*` endpoints guarded by constant-time `hmac.compare_digest` Bearer `API_TOKEN` when configured; optional `WS_REQUIRE_AUTH` added for `/ws/events` |
| Security Headers & CORS | Reviewed `main.py` & `core/errors.py` | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`; explicit CORS origin allowlist (`GET`/`POST`); structured JSON error handlers suppress stack traces |
| Dependency Vulnerabilities | `npm audit --omit=dev` (frontend) | `found 0 vulnerabilities` |

## 2. Confirmed Findings, Fixes & Residual Risks

| ID | Finding | Severity | Status / Fix |
| --- | --- | --- | --- |
| SEC-01 | Prompt injection defense in LLM map prompts could be bypassed if chunk text wasn't clearly delimited as untrusted input. | Medium | **Fixed** in `backend/app/summarize/prompts.py` (`PROMPT_VERSION = 2026-11-v1.2`): wrapped chunks in `<transcript_chunk>` XML delimiters and added explicit untrusted-input instruction. |
| SEC-02 | Numeric grounding substring check (`token in haystack`) allowed `"5"` to falsely match `"1500"`, potentially letting fabricated small numbers pass. | Medium | **Fixed** in `backend/app/summarize/grounding.py`: replaced substring match with numeric boundary regex `(?<!\d)(?<!\d\.)token(?!\d|\.\d)`. |
| SEC-03 | Optional WebSocket auth when `API_TOKEN` is configured. | Low | **Fixed** in `backend/app/api/ws.py` & `core/config.py`: added `WS_REQUIRE_AUTH` flag validating `?token=` or `Authorization: Bearer ...` via `hmac.compare_digest`. |
| SEC-04 | Unauthenticated mutating `/api/v1/ingest/*` endpoints when `API_TOKEN` is left empty. | Medium (Deployment) | **Documented**: local dev leaves `API_TOKEN` empty for ease of testing; internet-facing deployments MUST set a strong random `API_TOKEN` and restrict `CORS_ORIGINS`. |
| SEC-05 | Classic check-then-fetch DNS rebinding window in `guard_download_url()` -> `httpx.AsyncClient.get()`. | Low (Residual) | **Documented**: `httpx` performs its own DNS resolution after `guard_download_url`; pinning resolved IP inside a custom transport would eliminate the microsecond window. |
| SEC-06 | `docker-compose.yml` uses `concall/concall` default PostgreSQL credentials for local quickstart. | Low (Deployment) | **Documented**: `.env.example` instructs overriding `POSTGRES_PASSWORD` in non-local environments. |
