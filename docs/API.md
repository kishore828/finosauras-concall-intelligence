# API Reference

Base URL: `http://localhost:8000/api/v1` (the frontend proxies the same paths
at `http://localhost:3000/api/*`). Interactive schema: `http://localhost:8000/docs`.

## Health

| Endpoint | Purpose |
| --- | --- |
| `GET /health/live` | liveness (always 200 if the process is up) |
| `GET /health/ready` | readiness; checks database, Redis, worker heartbeat, and last exchange ingestion status |

```bash
curl -s http://localhost:8000/api/v1/health/ready
# {"status":"ready","checks":{"database":true,"redis":true,"worker_heartbeat":true,"ingestion":"success"}}
```

Note: an API HTTP 200 on `/health/live` only confirms the web process is up; `/health/ready` exposes `worker_heartbeat` and `ingestion` (`no_poll_yet` / `success` / `partial`) plus `ingestion_errors` if an exchange returned 403 or failed.

## Dashboard statistics

```bash
curl -s http://localhost:8000/api/v1/stats
```

Returns companies/filings/summaries/announcements/documents counts, filings
grouped by state, the last ingestion run and the worker heartbeat.

## Companies

```bash
curl -s "http://localhost:8000/api/v1/companies?search=wipro"
curl -s http://localhost:8000/api/v1/companies/1
```

`GET /companies?search=&limit=&offset=` — paged list with NSE/BSE
identifiers and filing counts.

## Filings

```bash
curl -s "http://localhost:8000/api/v1/filings?state=summarized&limit=20"
curl -s http://localhost:8000/api/v1/filings/7          # detail incl. transcript meta
curl -s http://localhost:8000/api/v1/filings/7/summary.md   # Markdown summary
curl -s http://localhost:8000/api/v1/filings/7/transcript.txt # extracted text
curl -s http://localhost:8000/api/v1/filings/7/document.pdf  # original PDF
```

`GET /filings?state=&company_id=&quarter=&limit=&offset=` — pipeline status per
transcript (state machine: discovered → … → summarized, with terminal states
`duplicate`, `not_a_transcript`, `failed`, …).

## Summaries

```bash
curl -s "http://localhost:8000/api/v1/summaries?latest_only=true"
curl -s http://localhost:8000/api/v1/summaries/3
```

`GET /summaries/{id}` returns the full **strict v1.1 payload** (TL;DR, key
developments, management commentary, financial performance, revenue &
profitability, segments, guidance, outlook, key metrics, Q&A, risks,
strategic initiatives, sentiment, missing fields, grounding report,
processing metadata).

## Announcements

```bash
curl -s "http://localhost:8000/api/v1/announcements?transcript_only=true"
```

Raw exchange announcements (NSE `seq_id` / BSE `NEWSID` preserved as
external ids) with classification flags and attachment URLs.

## Jobs

```bash
curl -s http://localhost:8000/api/v1/jobs?status=failure
```

Durable job records (attempts, retry schedule, last error) — the same data
the reconciliation sweep uses.

## Ingest (mutation endpoints; need `Authorization: Bearer $API_TOKEN` when set)

```bash
# poll NSE + BSE right now (also runs on the beat schedule)
curl -s -X POST http://localhost:8000/api/v1/ingest/poll \
     -H 'Content-Type: application/json' -d '{"exchanges": ["NSE", "BSE"]}'

# ingest one known transcript URL end to end
curl -s -X POST http://localhost:8000/api/v1/ingest/url \
     -H 'Content-Type: application/json' \
     -d '{"url": "https://www.wipro.com/.../q2fy27-earnings-transcript.pdf",
          "company_name": "Wipro Limited", "nse_symbol": "WIPRO",
          "bse_code": "507685", "quarter": "Q2 FY27", "call_date": "2026-10-15"}'

# deep poll window (backfill mode)
curl -s -X POST http://localhost:8000/api/v1/ingest/backfill \
     -H 'Content-Type: application/json' -d '{"days": 7}'
```

## Real-time events

- **WebSocket**: `ws://localhost:8000/ws/events` (`wss://` over HTTPS; optional `?token=$API_TOKEN` when `WS_REQUIRE_AUTH=true`)
  - Immediately emits `{"type": "connected", "schema_version": "1.1", "ts": "..."}` on connect.
  - Emits `filing.state` transitions and `summary.created` events **strictly after database commit** (`keepalive` frames every 15 s).
  - `summary.created` carries `event_id`, `type`, `schema_version`, `ts`, `filing_id`, `company_id`, `company`, `state`, and `data: {summary_id, filing_id, company_id, company: {id, name, nse_symbol, bse_code}, quarter, source_exchange, source_url, schema_version, summary: <full v1.1 JSON>}`.
  - Delivery semantics: at-most-once live pub/sub per active connection; clients reconnecting after a gap should refresh state via `GET /api/v1/filings` / `GET /api/v1/summaries`.
- **SSE fallback**: `GET /api/v1/events/stream` — `text/event-stream`.

```js
const ws = new WebSocket("ws://localhost:8000/ws/events");
ws.onmessage = (event) => console.log(JSON.parse(event.data));
```

## CLI equivalents

```bash
python -m app.cli ingest-url <url> --company "Wipro Limited" \
    --nse-symbol WIPRO --bse-code 507685 --quarter "Q2 FY27"
python -m app.cli ingest-file ./transcript.pdf --company "Wipro Limited" \
    --nse-symbol WIPRO --quarter "Q2 FY27" --source-url https://...
python -m app.cli backfill --days 7
python -m app.cli probe-exchanges   # live NSE/BSE reachability check
python -m app.cli import-samples --samples-dir ../samples
python -m app.cli init-db           # alembic upgrade head
```

## Error shape

Every error is JSON, never a stack trace:

```json
{"error": {"code": "not_found", "message": "filing not found"}}
```

Codes: `bad_request`, `validation_error`, `not_found`, `conflict`,
`payload_too_large`, `upstream_unavailable`, `exchange_blocked`,
`download_failed`, `llm_error`, `http_error`, `internal_error`.
