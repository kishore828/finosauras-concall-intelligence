"""Worker tasks: real Redis broker round-trip + eager processing logic.

The `redis` marker spins up a real Redis server via redislite (bundled
redis-server binary) and runs one true broker round trip so the queue path is
genuinely exercised, not just eager mode.
"""

import asyncio
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import pytest

redis = pytest.importorskip("redislite")
celery = pytest.importorskip("celery")

BACKEND_DIR = str(Path(__file__).resolve().parents[1])


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def redis_port() -> int:
    return _free_tcp_port()


@pytest.fixture(scope="module")
def redis_server(tmp_path_factory, redis_port):
    server = redis.Redis(
        str(tmp_path_factory.mktemp("redis") / "redis.db"),
        serverconfig={"port": str(redis_port), "bind": "127.0.0.1"},
    )
    yield server
    server.shutdown()


@pytest.fixture(scope="module")
def broker_url(redis_server, redis_port):
    assert redis_server.ping()
    return f"redis://127.0.0.1:{redis_port}/0"


@pytest.fixture(scope="module")
def celery_worker(broker_url, tmp_path_factory):
    """Start a real Celery worker subprocess against the redislite broker."""
    from app.worker.celery_app import celery_app

    celery_app.conf.update(broker_url=broker_url, result_backend=broker_url)
    env = {
        **os.environ,
        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
        "REDIS_URL": broker_url,
        "PYTHONPATH": BACKEND_DIR,
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "celery",
            "-A",
            "app.worker.celery_app",
            "worker",
            "--pool=solo",
            "--loglevel=warning",
            "-Q",
            "concall",
        ],
        cwd=BACKEND_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    time.sleep(5)
    yield proc
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.mark.redis
def test_real_broker_round_trip(broker_url, celery_worker):
    from app.worker.celery_app import celery_app

    celery_app.conf.update(broker_url=broker_url, result_backend=broker_url)
    async_result = celery_app.send_task("app.worker.tasks.heartbeat")
    result = async_result.get(timeout=30)
    assert result["ok"] is True


@pytest.mark.redis
def test_heartbeat_writes_redis_key(broker_url, redis_server):
    """The heartbeat task body writes a key into the configured Redis."""
    import app.worker.tasks as tasks
    from app.core.config import get_settings

    settings = get_settings()
    original = settings.redis_url
    settings.redis_url = broker_url
    try:
        result = tasks.heartbeat()
        assert result["ok"] is True
        value = redis_server.get("concall:heartbeat")
        assert value is not None
    finally:
        settings.redis_url = original


@pytest.mark.redis
def test_dispatch_due_reconciles_stale_filings(broker_url):
    """dispatch_due revives filings stuck in transient states past the cutoff."""
    import datetime as dt

    from app.core.config import get_settings
    from app.db.base import Base
    from app.db.models import Company, Filing, FilingSource, FilingState
    from app.db.session import make_engine, make_session_factory
    from app.worker.celery_app import celery_app

    celery_app.conf.update(broker_url=broker_url, result_backend=broker_url)
    db_path = os.environ["DATA_DIR"] + "/worker-test.db"
    settings = get_settings()
    original_url = settings.database_url
    original_stale = settings.stale_job_minutes
    settings.database_url = f"sqlite+aiosqlite:///{db_path}"
    settings.stale_job_minutes = 0
    engine = make_engine(settings=settings)
    factory = make_session_factory(engine)

    async def prepare():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as session:
            company = Company(name="Stale Ltd", slug="stale-ltd")
            session.add(company)
            await session.flush()
            session.add(
                Filing(
                    company_id=company.id,
                    state=FilingState.DOWNLOADING,
                    source=FilingSource.MANUAL,
                    last_state_change_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=1),
                )
            )
            await session.commit()

    try:
        asyncio.run(prepare())
        from app.worker import tasks as worker_tasks

        result = worker_tasks.dispatch_due()
        assert result["revived"]
        assert result["revived"][0] >= 1
    finally:
        settings.database_url = original_url
        settings.stale_job_minutes = original_stale
        asyncio.run(engine.dispose())
