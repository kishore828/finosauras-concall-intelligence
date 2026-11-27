"""FastAPI application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api.routes import (
    announcements,
    companies,
    documents,
    filings,
    health,
    ingest,
    jobs,
    stats,
    summaries,
)
from .api.ws import sse_router, ws_router
from .core.config import Settings, get_settings
from .core.errors import install_error_handlers
from .core.logging import get_logger, request_id_var, setup_logging
from .db.session import make_engine, make_session_factory
from .pipeline.events import bus

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    app.state.settings = settings
    app.state.engine = make_engine(settings=settings)
    app.state.session_factory = make_session_factory(app.state.engine)
    bus.start_redis_listener()
    logger.info("API started (env=%s)", settings.environment.value)
    try:
        yield
    finally:
        await bus.stop()
        await app.state.engine.dispose()


def _security_headers_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def _add_security_headers(request, call_next):  # noqa: ANN001, ANN202
        request_id_var.set(request.headers.get("X-Request-ID", "-"))
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level, json_output=settings.log_json)

    app = FastAPI(
        title="Concall Intelligence API",
        description=(
            "Real-time NSE/BSE earnings-call transcript pipeline: ingestion, "
            "extraction and LLM summaries. See /docs for the interactive schema."
        ),
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    _security_headers_middleware(app)
    install_error_handlers(app)

    prefix = settings.api_prefix
    app.include_router(health.router, prefix=prefix)
    app.include_router(companies.router, prefix=prefix)
    app.include_router(filings.router, prefix=prefix)
    app.include_router(summaries.router, prefix=prefix)
    app.include_router(announcements.router, prefix=prefix)
    app.include_router(jobs.router, prefix=prefix)
    app.include_router(stats.router, prefix=prefix)
    app.include_router(ingest.router, prefix=prefix)
    app.include_router(documents.router, prefix=prefix)
    app.include_router(sse_router, prefix=prefix)
    app.include_router(ws_router)  # canonical /ws/events (no /api/v1 prefix)

    return app


app = create_app()
