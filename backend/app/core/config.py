"""Application configuration.

Every runtime knob is an environment variable (12-factor). Secrets, such as the
LLM API key, are never written to disk by the application; they are read from
the process environment only. See `.env.example` at the repository root for a
documented template.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    DEV = "dev"
    TEST = "test"
    PROD = "prod"


class LLMProviderKind(StrEnum):
    OPENAI_COMPATIBLE = "openai_compatible"
    ZAI_CLI = "zai_cli"
    NONE = "none"


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings(BaseSettings):
    """All configuration, resolved from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # -- application -------------------------------------------------------
    app_name: str = "concall-intel"
    environment: Environment = Environment.DEV
    log_level: str = "INFO"
    log_json: bool = False
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    api_token: str = ""  # optional bearer token guarding mutating endpoints
    ws_require_auth: bool = False  # if True and api_token is set, require token on /ws/events

    # -- storage -----------------------------------------------------------
    database_url: str = "sqlite+aiosqlite:///./data/concall.db"
    db_echo: bool = False
    db_pool_size: int = 10
    redis_url: str = "redis://127.0.0.1:6379/0"
    data_dir: Path = Path("./data")
    watchlist_path: Path = Path("./config/watchlist.yaml")

    # -- LLM ----------------------------------------------------------------
    llm_provider: LLMProviderKind = LLMProviderKind.NONE
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = Field(default="", repr=False)
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.1
    llm_timeout_s: float = 150.0
    llm_max_retries: int = 3
    llm_max_concurrency: int = 2
    llm_zai_cli_path: str = "z-ai"

    # -- polling ------------------------------------------------------------
    poll_enabled: bool = True
    poll_interval_seconds: int = 60
    poll_lookback_hours: int = 48
    backfill_days: int = 7

    # -- HTTP behaviour ------------------------------------------------------
    request_timeout_s: float = 30.0
    download_timeout_s: float = 240.0
    max_download_mb: int = 60
    rate_limit_rps: float = 0.5  # per exchange host, worker-side token pacing
    max_http_retries: int = 4
    allow_private_hosts: bool = False
    allowed_download_hosts: str = ""  # comma-separated extra host allowlist
    xbrl_enabled: bool = False

    # -- worker --------------------------------------------------------------
    worker_concurrency: int = 4
    stale_job_minutes: int = 20
    job_max_attempts: int = 5
    retry_backoff_base_s: int = 30

    # -- summarisation ---------------------------------------------------------
    summary_prompt_version: str = "2026-11-v1.1"
    max_summary_chunks: int = 60

    @field_validator("log_level")
    @classmethod
    def _valid_log_level(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = value.upper()
        if upper not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return upper

    @property
    def cors_origin_list(self) -> list[str]:
        return _split_csv(self.cors_origins)

    @property
    def allowed_download_host_list(self) -> list[str]:
        return [host.lower() for host in _split_csv(self.allowed_download_hosts)]

    @property
    def documents_dir(self) -> Path:
        return self.data_dir / "documents"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.documents_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
