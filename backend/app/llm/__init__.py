"""LLM abstraction: providers, JSON extraction, registry."""

from app.llm.base import ChatMessage, LLMProvider, LLMResponse
from app.llm.json_utils import extract_json
from app.llm.openai_compat import OpenAICompatibleProvider
from app.llm.registry import build_provider
from app.llm.zai_cli import ZaiCliProvider

__all__ = [
    "ChatMessage",
    "LLMProvider",
    "LLMResponse",
    "OpenAICompatibleProvider",
    "ZaiCliProvider",
    "build_provider",
    "extract_json",
]
