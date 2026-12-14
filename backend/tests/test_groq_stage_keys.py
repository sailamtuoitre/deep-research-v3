import asyncio
from dataclasses import replace

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.shared.adapter.groq import create_groq_llm
from app.shared.llm import LLMRateLimited, LLMRequest


class Result(BaseModel):
    ok: bool


def settings(**kwargs):
    return Settings(
        _env_file=None, database_url="postgresql://localhost/test", groq_api_key=None,
        groq_api_key1=None, groq_api_key2=None, groq_api_key3=None,
    ).model_copy(update=kwargs)


def test_numbered_keys_take_precedence_and_legacy_fills_missing_stage():
    from pydantic import SecretStr

    config = settings(groq_api_key=SecretStr("legacy"), groq_api_key2=SecretStr("second"))
    assert {stage: key.get_secret_value() for stage, key in config.groq_stage_keys().items()} == {
        "planning": "legacy", "screening": "second", "reading": "legacy",
    }


def test_stage_keys_and_rate_limit_cooldown():
    from pydantic import SecretStr

    config = settings(
        groq_api_key1=SecretStr("planning-test"), groq_api_key2=SecretStr("screening-test"),
        groq_api_key3=SecretStr("reading-test"),
    )
    authorization = []

    def respond(request):
        authorization.append(request.headers["Authorization"])
        if authorization[-1] == "Bearer screening-test":
            return httpx.Response(429, headers={"Retry-After": "20"})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            llm = create_groq_llm(client, settings=config)
            request = LLMRequest(task="planning", prompt_version="test", system="", data="{}")
            assert (await llm.generate(request, Result)).output.ok
            screening = replace(request, task="screening")
            with pytest.raises(LLMRateLimited) as first:
                await llm.generate(screening, Result)
            assert first.value.retry_after == 20
            with pytest.raises(LLMRateLimited) as second:
                await llm.generate(screening, Result)
            assert 0 < second.value.retry_after <= 20
            assert (await llm.generate(replace(request, task="reading"), Result)).output.ok

    asyncio.run(exercise())
    assert authorization == ["Bearer planning-test", "Bearer screening-test", "Bearer reading-test"]
