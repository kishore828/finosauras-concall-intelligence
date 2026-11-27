"""LLM utilities and providers (no real network needed)."""

import json
import stat

import httpx
import pytest
import respx

from app.core.config import Settings
from app.core.errors import LLMError
from app.llm.json_utils import extract_json
from app.llm.openai_compat import OpenAICompatibleProvider


def test_extract_json_plain():
    assert extract_json('{"a": 1}') == {"a": 1}


def test_extract_json_fenced_with_prose():
    text = 'Here you go:\n```json\n{"a": [1, 2], "b": {"c": "x"}}\n```\nthanks'
    assert extract_json(text) == {"a": [1, 2], "b": {"c": "x"}}


def test_extract_json_trailing_commas_and_smart_quotes():
    text = '{"list": [1, 2,], "note": "it’s fine"}'
    parsed = extract_json(text)
    assert parsed["list"] == [1, 2]


def test_extract_json_first_balanced_object():
    text = 'noise {"a": {"deep": [1]}, "keep": "brace } inside"} more'
    parsed = extract_json(text)
    assert parsed["keep"] == "brace } inside"


def test_extract_json_failure():
    with pytest.raises(ValueError):
        extract_json("absolutely no json here")


def test_extract_json_empty():
    with pytest.raises(ValueError):
        extract_json("   ")


def _settings(**overrides) -> Settings:
    return Settings(llm_provider="openai_compatible", llm_api_key="test-key",
                    llm_base_url="https://llm.test/v1", llm_model="test-model",
                    llm_max_retries=2, rate_limit_rps=50, environment="test", **overrides)


@respx.mock
async def test_openai_provider_success():
    respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "hello"}}],
                "model": "test-model",
                "usage": {"total_tokens": 5},
            },
        )
    )
    from app.llm.base import ChatMessage

    provider = OpenAICompatibleProvider(_settings())
    response = await provider.complete([ChatMessage(role="user", content="hi")])
    assert response.content == "hello"
    assert response.provider == "openai_compatible"
    assert response.usage["total_tokens"] == 5
    await provider.close()


@respx.mock
async def test_openai_provider_retries_then_succeeds():
    route = respx.post("https://llm.test/v1/chat/completions").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
        ]
    )
    from app.llm.base import ChatMessage

    provider = OpenAICompatibleProvider(_settings())
    response = await provider.complete([ChatMessage(role="user", content="hi")])
    assert response.content == "ok"
    assert route.call_count == 2
    await provider.close()


@respx.mock
async def test_openai_provider_401_is_terminal():
    respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(401)
    )
    from app.llm.base import ChatMessage

    provider = OpenAICompatibleProvider(_settings())
    with pytest.raises(LLMError, match="API key"):
        await provider.complete([ChatMessage(role="user", content="hi")])
    await provider.close()


@respx.mock
async def test_openai_provider_empty_choices():
    respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": []})
    )
    from app.llm.base import ChatMessage

    provider = OpenAICompatibleProvider(_settings())
    with pytest.raises(LLMError, match="no choices"):
        await provider.complete([ChatMessage(role="user", content="hi")])
    await provider.close()


def test_provider_requires_api_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(LLMError, match="LLM_API_KEY"):
        OpenAICompatibleProvider(
            Settings(_env_file=None, llm_provider="openai_compatible", llm_api_key="")
        )


def _write_fake_cli(tmp_path, script_body: str):
    import sys

    suffix = ".cmd" if sys.platform == "win32" else ".sh"
    cli = tmp_path / f"fake-zai{suffix}"
    cli.write_text(script_body, encoding="utf-8")
    cli.chmod(cli.stat().st_mode | stat.S_IEXEC)
    return str(cli)


def test_zai_cli_provider_success(tmp_path):
    import asyncio

    from app.core.config import Settings
    from app.llm.zai_cli import ZaiCliProvider

    # "$7" is the -o output file: [cli, chat, -p, P, -s, S, -o, OUT]
    cli = _write_fake_cli(
        tmp_path,
        "#!/bin/sh\n"
        'printf \'{"choices": [{"message": {"content": "{\\\\\"ok\\\\\": true}"}}],'
        ' "model": "fake-glm"}\' > "$7"\n',
    )
    provider = ZaiCliProvider(
        settings=Settings(llm_provider="zai_cli", llm_max_retries=1), cli_path=cli
    )
    from app.llm.base import ChatMessage

    response = asyncio.run(
        provider.complete([ChatMessage(role="user", content="hello")], timeout_s=20)
    )
    assert response.model == "fake-glm"
    assert response.provider == "zai_cli"


def test_zai_cli_provider_failure(tmp_path):
    import asyncio

    from app.core.config import Settings
    from app.llm.zai_cli import ZaiCliProvider
    from app.llm.base import ChatMessage

    cli = _write_fake_cli(tmp_path, "#!/bin/sh\nexit 3\n")
    provider = ZaiCliProvider(settings=Settings(llm_provider="zai_cli", llm_max_retries=1), cli_path=cli)
    with pytest.raises(LLMError, match="failed after retries"):
        asyncio.run(
            provider.complete(
                [ChatMessage(role="user", content="hello")], timeout_s=20
            )
        )
