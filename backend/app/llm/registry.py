"""LLM provider registry: builds the configured provider from settings."""

from __future__ import annotations

from ..core.config import LLMProviderKind, Settings
from ..core.errors import LLMError
from .base import LLMProvider
from .openai_compat import OpenAICompatibleProvider
from .zai_cli import ZaiCliProvider


def build_provider(settings: Settings | None = None) -> LLMProvider | None:
    settings = settings or Settings()
    kind = settings.llm_provider
    if kind == LLMProviderKind.NONE:
        return None
    if kind == LLMProviderKind.OPENAI_COMPATIBLE:
        return OpenAICompatibleProvider(settings)
    if kind == LLMProviderKind.ZAI_CLI:
        return ZaiCliProvider(settings)
    raise LLMError(f"unknown LLM provider: {kind}")
