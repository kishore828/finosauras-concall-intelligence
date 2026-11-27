"""Watchlist configuration: the companies the poller tracks.

The watchlist is a YAML file (``config/watchlist.yaml``) so operators can add
companies without touching code. Every entry carries the exchange identifiers
used by the adapters and optional aliases for name-based matching.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

_SUFFIX_RE = re.compile(
    r"\b(ltd|limited|india|inc|corp|corporation|co|company|pvt|private|holdings?)\b",
    re.IGNORECASE,
)


def normalize_name(name: str) -> str:
    """Canonical form for cross-exchange company matching."""

    text = name.replace("&", " and ").lower()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    tokens = [token for token in text.split() if not _SUFFIX_RE.fullmatch(token)]
    return " ".join(tokens)


class WatchlistCompany(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    sector: str | None = None
    nse_symbol: str | None = None
    bse_code: str | None = None
    isin: str | None = None
    aliases: list[str] = Field(default_factory=list)

    @field_validator("nse_symbol", "bse_code")
    @classmethod
    def _clean_identifier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None

    @property
    def slug(self) -> str:
        from ..core.security import slugify

        return slugify(self.name)


class Watchlist(BaseModel):
    companies: list[WatchlistCompany] = Field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> Watchlist:
        raw_path = Path(path)
        if not raw_path.exists() and str(path).replace("\\", "/").lstrip("./") == "config/watchlist.yaml":
            repo_fallback = Path(__file__).resolve().parents[3] / "config" / "watchlist.yaml"
            if repo_fallback.exists():
                raw_path = repo_fallback
        if not raw_path.exists():
            raise FileNotFoundError(f"watchlist file not found: {path}")
        with raw_path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        if not isinstance(data, dict) or "companies" not in data:
            raise ValueError(
                f"watchlist file {path} must be a mapping with a 'companies' list"
            )
        return cls.model_validate(data)

    def match(
        self,
        *,
        nse_symbol: str | None = None,
        bse_code: str | None = None,
        isin: str | None = None,
        name: str | None = None,
    ) -> WatchlistCompany | None:
        for company in self.companies:
            if nse_symbol and company.nse_symbol == nse_symbol.strip().upper():
                return company
            if bse_code and company.bse_code == str(bse_code).strip():
                return company
            if isin and company.isin == isin.strip().upper():
                return company
        if name:
            normalized = normalize_name(name)
            for company in self.companies:
                candidates = [company.name, *company.aliases]
                if any(normalize_name(candidate) == normalized for candidate in candidates):
                    return company
        return None
