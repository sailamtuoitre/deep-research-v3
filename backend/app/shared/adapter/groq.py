import asyncio
import json
from math import isfinite
from time import monotonic, perf_counter

import httpx

from app.core.config import Settings
from app.shared.llm import (
    LLMProviderError,
    LLMRateLimited,
    LLMRequestTooLarge,
    LLMRequest,
    LLMResult,
    LLMSchemaError,
    LLMTimeoutError,
    T,
)


class GroqLLM:
    """Gọi Groq Chat Completions qua HTTP client do backend quản lý."""

    def __init__(
        self, client: httpx.AsyncClient, *, api_key: str | None = None,
        stage_keys: dict[str, str] | None = None, model: str,
    ) -> None:
        self._client = client
        self._api_key = api_key
        self._model = model
        self._stage_keys = dict(stage_keys or {})
        self._retry_at: dict[str, float] = {}

    async def generate(self, request: LLMRequest, output_type: type[T]) -> LLMResult[T]:
        api_key = self._stage_keys.get(request.task) or self._api_key
        if api_key is None:
            raise LLMProviderError("Groq is not configured for this task.")
        remaining = self._retry_at.get(api_key, 0.0) - monotonic()
        if remaining > 0:
            raise LLMRateLimited(remaining)

        schema = json.dumps(output_type.model_json_schema(), ensure_ascii=False)
        system = (
            f"{request.system}\n\n"
            f"Return a single JSON object that matches this JSON Schema:\n{schema}"
        )
        started = perf_counter()
        try:
            async with asyncio.timeout(request.timeout_s):
                response = await self._client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": self._model,
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": request.data},
                        ],
                        "response_format": {"type": "json_object"},
                        "max_completion_tokens": request.max_output_tokens,
                    },
                    timeout=request.timeout_s,
                )
            response.raise_for_status()
        except (TimeoutError, httpx.TimeoutException):
            raise LLMTimeoutError("Groq request timed out") from None
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            if status == 413:
                raise LLMRequestTooLarge("Groq rejected the request size") from None
            if status == 429:
                try:
                    retry_after = float(error.response.headers["retry-after"])
                except (KeyError, ValueError):
                    retry_after = None
                if retry_after is None or not isfinite(retry_after) or retry_after < 0:
                    retry_after = 30.0
                self._retry_at[api_key] = max(
                    self._retry_at.get(api_key, 0.0), monotonic() + retry_after,
                )
                raise LLMRateLimited(retry_after) from None
            if status == 400:
                try:
                    code = error.response.json()["error"]["code"]
                except (ValueError, KeyError, TypeError):
                    code = None
                if code == "json_validate_failed":
                    raise LLMSchemaError("Groq could not generate valid JSON") from None
            raise LLMProviderError(f"Groq returned HTTP {status}") from None
        except httpx.RequestError:
            raise LLMProviderError("Groq request failed") from None

        try:
            choice = response.json()["choices"][0]
            if choice.get("finish_reason") == "length":
                raise LLMSchemaError("Groq response reached the output token limit")
            output = output_type.model_validate_json(choice["message"]["content"])
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LLMSchemaError("Groq response did not match the requested schema") from None

        return LLMResult(
            output=output,
            model=self._model,
            latency_ms=int((perf_counter() - started) * 1000),
        )


def create_groq_llm(client: httpx.AsyncClient, *, settings: Settings) -> GroqLLM:
    return GroqLLM(
        client,
        stage_keys={stage: key.get_secret_value() for stage, key in settings.groq_stage_keys().items()},
        model=settings.groq_model,
    )
