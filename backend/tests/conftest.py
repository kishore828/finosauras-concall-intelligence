"""Shared pytest fixtures.

Environment variables are set BEFORE any app import (conftest loads first).
Tests run against a temporary SQLite database by default; a separate module
runs the same suite against real PostgreSQL when available.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="concall-tests-"))
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP}/test.db"
os.environ["DATA_DIR"] = str(_TMP)
os.environ["LLM_PROVIDER"] = "none"
os.environ["ENVIRONMENT"] = "test"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6390/0"
os.environ["POLL_INTERVAL_SECONDS"] = "3600"

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import make_engine, make_session_factory  # noqa: E402


@pytest.fixture()
def settings():
    return get_settings()


@pytest_asyncio.fixture()
async def engine():
    engine = make_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture()
async def session_factory(engine):
    return make_session_factory(engine)


WATCHLIST_YAML = """
companies:
  - name: Wipro Limited
    nse_symbol: WIPRO
    bse_code: "507685"
    sector: Information Technology
    aliases: [Wipro]
  - name: Test Motors Limited
    nse_symbol: TESTM
    bse_code: "500999"
    sector: Automobiles
    aliases: [Test Motors]
"""


@pytest.fixture()
def watchlist_file(tmp_path: Path) -> Path:
    path = tmp_path / "watchlist.yaml"
    path.write_text(WATCHLIST_YAML, encoding="utf-8")
    return path


class FakeProvider:
    """Deterministic provider: valid map output, valid final output."""

    name = "fake"
    model = "fake-1"

    def __init__(self) -> None:
        self.calls = 0
        self.fail_times = 0

    async def complete(self, messages, **kwargs):  # noqa: ANN001, ANN003
        self.calls += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("simulated LLM outage")
        user = messages[-1].content
        if "DIGEST:" in user:
            content = json.dumps(
                {
                    "tldr": [
                        {
                            "point": "Revenue grew 11.8% YoY with margin expansion",
                            "evidence": "up 11.8% vis-a-vis Q2 FY26",
                            "page": 1,
                        },
                        {
                            "point": "Management expects strong H2 demand",
                            "evidence": "We expect strong demand in H2 FY27",
                            "page": 2,
                        },
                    ],
                    "management_sentiment": {
                        "overall": "positive",
                        "confidence": 0.7,
                        "rationale": "growth language dominates",
                    },
                    "missing_fields": [],
                }
            )
        else:
            content = json.dumps(
                {
                    "management_commentary": [
                        {
                            "point": "Management expects margin tailwinds",
                            "speaker": "CFO",
                            "tone": "confident",
                            "evidence": "margin tailwinds",
                            "page": 1,
                        }
                    ],
                    "financial_performance": [
                        {
                            "point": "Revenue grew 11.8% YoY to INR 1,450 crore",
                            "evidence": "up 11.8% vis-a-vis Q2 FY26",
                            "page": 1,
                        }
                    ],
                    "key_metrics": [
                        {
                            "metric": "Revenue",
                            "value": "INR 1,450 crore",
                            "change_yoy": "11.8%",
                            "page": 1,
                        },
                        {
                            "metric": "Fabricated metric",
                            "value": "INR 7,777 crore",
                            "page": 1,
                        },
                    ],
                    "segment_performance": [
                        {
                            "segment": "Domestic",
                            "notes": "Volume growth of 9%",
                            "evidence": "Domestic volume",
                            "page": 1,
                        }
                    ],
                    "guidance": [
                        {
                            "point": "We expect strong demand in H2 FY27",
                            "area": "demand",
                            "timeline": "H2 FY27",
                            "evidence": "We expect strong demand",
                            "page": 2,
                        }
                    ],
                    "notable_qa": [
                        {
                            "question": "What drove margins?",
                            "answer": "Product mix improvements",
                            "asked_by": "Rohit Rao",
                            "evidence": "Product mix improvements",
                            "page": 2,
                        }
                    ],
                    "risks": [
                        {
                            "point": "Commodity cost pressure",
                            "evidence": "commodity cost pressure",
                            "page": 1,
                        }
                    ],
                    "strategic_initiatives": [],
                    "key_developments": [],
                    "revenue_profitability": [],
                    "management_outlook": [],
                }
            )
        from app.llm.base import LLMResponse

        return LLMResponse(content=content, provider="fake", model="fake-1", usage={"total_tokens": 10})

    async def close(self) -> None:
        return None


@pytest.fixture()
def fake_provider():
    return FakeProvider()
