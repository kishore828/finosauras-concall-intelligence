"""z-ai CLI provider (sandbox convenience, not a production path).

Wraps the locally configured ``z-ai chat`` CLI so the pipeline can produce
REAL summaries in this build environment without external credentials.
Production deployments should use LLM_PROVIDER=openai_compatible with their
own endpoint and key; this provider exists only where the CLI is installed.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import tempfile
from pathlib import Path

from ..core.config import Settings, get_settings
from ..core.errors import LLMError
from ..core.logging import get_logger
from .base import ChatMessage, LLMResponse, assert_messages

logger = get_logger(__name__)


class ZaiCliProvider:
    name = "zai_cli"

    def __init__(self, settings: Settings | None = None, cli_path: str | None = None) -> None:
        self.settings = settings or get_settings()
        self.cli_path = cli_path or self.settings.llm_zai_cli_path
        self.model = "zai-cli"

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
        started = asyncio.get_running_loop().time()
        last_error: Exception | None = None
        for attempt in range(1, self.settings.llm_max_retries + 2):
            try:
                return await self._single_call(
                    messages, timeout_s=timeout_s, started=started
                )
            except LLMError as exc:
                last_error = exc
                if attempt > self.settings.llm_max_retries:
                    break
                delay = min(60.0, 3.0 * (2 ** (attempt - 1))) + random.uniform(0, 2.0)
                logger.warning(
                    "z-ai CLI call failed (%s); retry %d in %.1fs",
                    str(exc)[:120],
                    attempt,
                    delay,
                )
                await asyncio.sleep(delay)
        raise LLMError(f"z-ai CLI failed after retries: {last_error}")

    async def _single_call(
        self,
        messages: list[ChatMessage],
        *,
        timeout_s: float | None,
        started: float,
    ) -> LLMResponse:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        prompt = "\n\n".join(m.content for m in messages if m.role != "system")

        with tempfile.TemporaryDirectory(prefix="zai-cli-") as tmp:
            out_path = Path(tmp) / "out.json"
            command = [
                self.cli_path,
                "chat",
                "-p",
                prompt,
                "-s",
                system,
                "-o",
                str(out_path),
            ]
            try:
                process = await asyncio.create_subprocess_exec(
                    *command,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                    env={**os.environ, "PYTHONUNBUFFERED": "1"},
                )
            except FileNotFoundError as exc:
                raise LLMError(
                    f"z-ai CLI not found at {self.cli_path!r}; "
                    "use LLM_PROVIDER=openai_compatible in production"
                ) from exc
            try:
                _, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout_s or self.settings.llm_timeout_s,
                )
            except TimeoutError as exc:
                process.kill()
                raise LLMError("z-ai CLI timed out") from exc
            if process.returncode != 0:
                raise LLMError(
                    f"z-ai CLI exited with {process.returncode}: "
                    f"{stderr.decode(errors='replace')[:300]}"
                )
            if not out_path.exists():
                raise LLMError("z-ai CLI produced no output file")
            try:
                data = json.loads(out_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise LLMError("z-ai CLI output is not valid JSON") from exc

        choices = data.get("choices") or []
        if not choices:
            raise LLMError("z-ai CLI output has no choices")
        content = (choices[0].get("message") or {}).get("content") or ""
        if not content:
            raise LLMError("z-ai CLI returned an empty completion")
        latency = round(asyncio.get_running_loop().time() - started, 3)
        return LLMResponse(
            content=content,
            provider=self.name,
            model=data.get("model") or self.model,
            usage=data.get("usage") or {},
            latency_s=latency,
        )

    async def close(self) -> None:
        return None
