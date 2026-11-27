"""Provider-independent LLM abstraction.

Providers implement :class:`LLMProvider`. The application never talks to a
specific vendor SDK; model, endpoint and key are configuration (env vars), so
switching providers is a config change, not a code change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from ..core.errors import LLMError


@dataclass
class ChatMessage:
    role: str  # "system" | "user" | "assistant"
    content: str

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass
class LLMResponse:
    content: str
    provider: str
    model: str
    usage: dict = field(default_factory=dict)
    latency_s: float = 0.0


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model: str

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_json: bool = False,
        timeout_s: float | None = None,
    ) -> LLMResponse:
        """Run a chat completion. Raises LLMError on failure."""

    async def close(self) -> None:
        """Release resources."""


def assert_messages(messages: list[ChatMessage]) -> None:
    if not messages:
        raise LLMError("empty message list passed to LLM provider")
    for message in messages:
        if message.role not in {"system", "user", "assistant"}:
            raise LLMError(f"invalid message role: {message.role!r}")
