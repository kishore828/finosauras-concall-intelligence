"""OpenAI-compatible chat-completions provider.

Works with any endpoint exposing ``POST {base_url}/chat/completions``
(OpenAI, Azure-style gateways, vLLM, Ollama with the OpenAI adapter, GLM, ...).
Configuration only: base URL, API key and model are env vars.
"""

from __future__ import annotations

import asyncio
import random
import time
from typing import Any

import httpx

from ..core.config import Settings, get_settings
from ..core.errors import LLMError
from ..core.logging import get_logger
from .base import ChatMessage, LLMResponse, assert_messages

logger = get_logger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if not self.settings.llm_api_key:
            raise LLMError(
                "LLM_API_KEY is not configured; set it in the environment "
                "(see .env.example and docs/DEPLOYMENT.md)"
            )
        self.base_url = self.settings.llm_base_url.rstrip("/")
        self.model = self.settings.llm_model
        self._client: httpx.AsyncClient | None = None

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.settings.llm_timeout_s, connect=15.0),
                headers={
                    "Authorization": f"Bearer {self.settings.llm_api_key}",
                    "Content-Type": "application/json",
                },
            )
        return self._client

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_json: bool = False,
        timeout_s: float | None = None,
    ) -> LLMResponse:
        assert_messages(messages)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [message.as_dict() for message in messages],
            "temperature": self.settings.llm_temperature if temperature is None else temperature,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if response_json:
            payload["response_format"] = {"type": "json_object"}

        client = await self._ensure_client()
        started = time.monotonic()
        attempt = 0
        last_error: Exception | None = None
        response: httpx.Response | None = None
        while True:
            try:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    timeout=timeout_s or self.settings.llm_timeout_s,
                )
            except httpx.TimeoutException as exc:
                last_error = exc
                response = None
            except httpx.HTTPError as exc:
                last_error = exc
                response = None
            else:
                if response.status_code in {401, 403}:
                    raise LLMError(
                        f"LLM provider rejected the API key ({response.status_code})",
                        retryable=False,
                    )
                if (
                    response.status_code == 400
                    and "response_format" in payload
                    and any(
                        tok in response.text.lower()
                        for tok in ("response_format", "json_validate", "failed to validate json")
                    )
                ):
                    logger.warning("LLM provider rejected json response_format; retrying without it")
                    payload.pop("response_format", None)
                    continue
                if response.status_code not in RETRYABLE_STATUS:
                    return self._parse_response(response, started)
            attempt += 1
            retry_after = None if response is None else response.headers.get("Retry-After")
            ra_seconds = float(retry_after) if retry_after and retry_after.isdigit() else None
            if attempt > self.settings.llm_max_retries:
                raise LLMError(
                    f"LLM provider failed after {attempt} attempts: "
                    f"{response.status_code if response is not None else type(last_error).__name__}",
                    retryable=True,
                    retry_after=ra_seconds,
                )
            delay = min(60.0, 1.0 * (2 ** (attempt - 1))) + random.uniform(0, 0.75)
            if ra_seconds is not None:
                delay = max(delay, ra_seconds)
            logger.warning("LLM retry %d in %.1fs", attempt, delay)
            await asyncio.sleep(delay)

    def _parse_response(self, response: httpx.Response, started: float) -> LLMResponse:
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError(
                f"LLM provider returned non-JSON response (HTTP {response.status_code})",
                retryable=response.status_code >= 500,
            ) from exc
        if response.status_code >= 400:
            err = data.get("error") if isinstance(data, dict) else None
            msg = err.get("message") if isinstance(err, dict) else str(data)[:200]
            raise LLMError(
                f"LLM provider error ({response.status_code}): {msg}",
                retryable=response.status_code >= 500,
            )
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("LLM provider returned no choices")
        content = choices[0].get("message", {}).get("content")
        if not content:
            raise LLMError("LLM provider returned an empty completion")
        return LLMResponse(
            content=content,
            provider=self.name,
            model=data.get("model") or self.model,
            usage=data.get("usage") or {},
            latency_s=round(time.monotonic() - started, 3),
        )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
