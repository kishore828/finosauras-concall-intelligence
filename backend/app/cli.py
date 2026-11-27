"""Command-line interface.

Subcommands:
    ingest-url <url> ...   ingest one known transcript URL and process it
    backfill --days N      deep poll window across the watchlist
    probe-exchanges        live connectivity check for NSE/BSE (evaluator tool)
    init-db                create the schema via Alembic migrations
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime as dt
import json
import sys


def _cmd_ingest_url(args: argparse.Namespace) -> int:
    from .core.config import get_settings
    from .db.session import make_engine, make_session_factory
    from .ingest.service import ingest_manual_url
    from .pipeline.dispatch import process_filing_with_fallback

    settings = get_settings()
    settings.ensure_dirs()

    async def run() -> int:
        engine = make_engine(settings=settings)
        session_factory = make_session_factory(engine)
        try:
            filing = await ingest_manual_url(
                session_factory,
                settings,
                url=args.url,
                company_name=args.company,
                nse_symbol=args.nse_symbol,
                bse_code=args.bse_code,
                quarter=args.quarter,
                call_date=args.call_date,
                headline=args.headline,
            )
        finally:
            await engine.dispose()
        print(f"filing {filing.id} state={filing.state.value}")
        if filing.state.value == "duplicate":
            return 0
        state = await process_filing_with_fallback(filing.id, settings)
        print(f"final state: {state}")
        return 0 if state in {"summarized", "queued"} else 1

    return asyncio.run(run())


def _cmd_ingest_file(args: argparse.Namespace) -> int:
    from .core.config import get_settings
    from .db.session import make_engine, make_session_factory
    from .ingest.service import ingest_local_file
    from .pipeline.dispatch import run_inline

    settings = get_settings()
    settings.ensure_dirs()

    async def run() -> int:
        engine = make_engine(settings=settings)
        session_factory = make_session_factory(engine)
        try:
            filing = await ingest_local_file(
                session_factory,
                settings,
                file_path=args.file,
                company_name=args.company,
                nse_symbol=args.nse_symbol,
                bse_code=args.bse_code,
                quarter=args.quarter,
                call_date=args.call_date,
                source_url=args.source_url,
                headline=args.headline,
            )
        finally:
            await engine.dispose()
        print(f"filing {filing.id} state={filing.state.value}")
        if filing.state.value in {"duplicate", "summarized"}:
            return 0
        state = await run_inline(filing.id, settings)
        print(f"final state: {state}")
        return 0 if state == "summarized" else 1

    return asyncio.run(run())


def _cmd_backfill(args: argparse.Namespace) -> int:
    from .core.config import get_settings
    from .db.session import make_engine, make_session_factory
    from .ingest.service import run_poll
    from .ingest.watchlist import Watchlist
    from .worker.tasks import send_process_filing

    settings = get_settings()
    settings.ensure_dirs()
    watchlist = Watchlist.load(settings.watchlist_path)
    engine = make_engine(settings=settings)
    session_factory = make_session_factory(engine)

    async def run() -> int:
        try:
            stats = await run_poll(
                session_factory,
                settings,
                watchlist,
                since=dt.datetime.now(dt.UTC) - dt.timedelta(days=args.days),
                mode="backfill",
            )
        finally:
            await engine.dispose()
        print(json.dumps(stats.as_dict(), indent=1))
        dispatched = 0
        for filing_id in stats.filings:
            if send_process_filing(filing_id):
                dispatched += 1
        if not dispatched:
            from .pipeline.dispatch import run_inline

            for filing_id in stats.filings:
                state = asyncio.run(run_inline(filing_id, settings))
                print(f"filing {filing_id}: {state}")
        print(f"dispatched {dispatched}/{len(stats.filings)} filings to the worker")
        return 0

    return asyncio.run(run())


def _cmd_probe_exchanges(_args: argparse.Namespace) -> int:
    """Connectivity probe: run this on a network where the exchanges are allowed."""

    import httpx

    targets = {
        "NSE announcements API": (
            "https://www.nseindia.com/api/corporate-announcements?index=equities",
            {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"},
            "https://www.nseindia.com/option-chain",
        ),
        "BSE announcements API": (
            "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
            "?pageno=1&strCat=-1&subcategory=-1&strPrevDate=20261120&strToDate=20261127"
            "&strSearch=P&strScrip=500331&strType=C",
            {
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
                "Accept": "application/json, text/plain, */*",
                "Origin": "https://www.bseindia.com",
                "Referer": "https://www.bseindia.com/",
            },
            None,
        ),
    }
    report: dict[str, dict] = {}
    with httpx.Client(timeout=20.0, follow_redirects=True) as client:
        for name, (url, headers, prime) in targets.items():
            cookies_primed = 0
            if prime:
                with contextlib.suppress(Exception):
                    client.get(prime, headers=headers, timeout=15.0)
                    cookies_primed = len(client.cookies.jar)
            try:
                response = client.get(url, headers=headers)
                verdict = "ok" if response.status_code == 200 else "blocked"
                body: object = None
                with contextlib.suppress(Exception):
                    body = response.json()
                    if isinstance(body, (list, dict)):
                        verdict = "ok"
                        body = f"{len(body) if not isinstance(body, dict) else len(body.get('data') or body.get('Table') or [])} records"
                report[name] = {
                    "status": response.status_code,
                    "verdict": verdict,
                    "detail": str(body)[:120],
                    "cookies_primed": cookies_primed,
                }
            except Exception as exc:  # noqa: BLE001
                report[name] = {"verdict": "unreachable", "detail": type(exc).__name__}
    print(json.dumps(report, indent=1))
    blocked = [name for name, item in report.items() if item.get("verdict") != "ok"]
    if blocked:
        print(f"\nNOT reachable from this network: {', '.join(blocked)}")
        print("The pipeline degrades gracefully; run it from a network where these hosts are allowed.")
        return 2
    return 0


def _cmd_init_db(_args: argparse.Namespace) -> int:
    from alembic.config import Config

    from alembic import command

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    print("database schema up to date")
    return 0


def _cmd_import_samples(args: argparse.Namespace) -> int:
    from .core.config import get_settings
    from .db.session import make_engine, make_session_factory
    from .ingest.service import import_samples

    settings = get_settings()
    settings.ensure_dirs()

    async def run() -> int:
        engine = make_engine(settings=settings)
        session_factory = make_session_factory(engine)
        try:
            result = await import_samples(session_factory, settings, args.samples_dir)
        finally:
            await engine.dispose()
        print(json.dumps(result))
        return 0

    return asyncio.run(run())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="concall", description="Concall Intelligence CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    ingest_url = sub.add_parser("ingest-url", help="ingest one transcript URL end to end")
    ingest_url.add_argument("url")
    ingest_url.add_argument("--company", required=True, help="company legal name")
    ingest_url.add_argument("--nse-symbol")
    ingest_url.add_argument("--bse-code")
    ingest_url.add_argument("--quarter", help="e.g. Q2 FY27")
    ingest_url.add_argument("--call-date", help="ISO date, e.g. 2026-10-15")
    ingest_url.add_argument("--headline")
    ingest_url.set_defaults(func=_cmd_ingest_url)

    ingest_file = sub.add_parser("ingest-file", help="ingest a local PDF transcript end to end")
    ingest_file.add_argument("file")
    ingest_file.add_argument("--company", required=True, help="company legal name")
    ingest_file.add_argument("--nse-symbol")
    ingest_file.add_argument("--bse-code")
    ingest_file.add_argument("--quarter", help="e.g. Q2 FY27")
    ingest_file.add_argument("--call-date", help="ISO date, e.g. 2026-10-15")
    ingest_file.add_argument("--source-url", help="public URL the file was fetched from (provenance)")
    ingest_file.add_argument("--headline")
    ingest_file.set_defaults(func=_cmd_ingest_file)

    backfill = sub.add_parser("backfill", help="deep poll + process")
    backfill.add_argument("--days", type=int, default=7, help="look-back window in days")
    backfill.set_defaults(func=_cmd_backfill)

    probe = sub.add_parser("probe-exchanges", help="verify NSE/BSE reachability")
    probe.set_defaults(func=_cmd_probe_exchanges)

    init_db = sub.add_parser("init-db", help="apply Alembic migrations")
    init_db.set_defaults(func=_cmd_init_db)

    samples = sub.add_parser("import-samples", help="idempotently import precomputed samples/")
    samples.add_argument("--samples-dir", default="../samples", help="path to samples directory")
    samples.set_defaults(func=_cmd_import_samples)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
