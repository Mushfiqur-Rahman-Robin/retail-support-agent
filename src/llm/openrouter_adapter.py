"""The OpenRouter completion adapter (ED-07, ED-21).

Plain HTTP over httpx against the OpenAI compatible chat completions
endpoint: no provider SDK in feature code (U-01). Bounded retries (max 2,
backoff) on retryable statuses, strict timeouts on every call, and cached
token usage recorded for the cost accounting (U-04).
"""

import asyncio
import time
from typing import Any

import httpx

from src.config import Settings
from src.domain.ports import (
    ChatMessage,
    CompletionResult,
    ProviderError,
    ProviderTimeoutError,
)
from src.llm.provider_schemas import OpenRouterCompletionResponse

OPENROUTER_COMPLETIONS_PATH: str = "/chat/completions"
MAX_PROVIDER_RETRIES: int = 2
"""Bounded retries on 429 and 5xx (U-05), backoff between attempts."""

RETRY_BACKOFF_SECONDS: float = 0.5
"""Base backoff between provider retries, doubled per attempt (U-05)."""

RETRYABLE_STATUSES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})
CREDENTIAL_FALLBACK_STATUSES: frozenset[int] = frozenset({401, 402, 403})
"""Authentication and quota responses that may rotate to the fallback key (ED-55)."""


class OpenRouterAdapter:
    """The primary completion adapter (ED-07)."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        """Wire the typed settings and the injected HTTP client (the seam)."""
        self._settings = settings
        self._client = client

    @property
    def provider(self) -> str:
        """The provider identifier recorded on usage rows."""
        return "openrouter"

    @property
    def model(self) -> str:
        """The pinned model id (ED-07)."""
        return self._settings.openrouter_model

    async def complete(
        self,
        messages: tuple[ChatMessage, ...],
        prompt_id: str,
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        output_schema: dict[str, object] | None = None,
    ) -> CompletionResult:
        """Complete one prompt through OpenRouter with bounded retries."""
        started = time.monotonic()
        payload: dict[str, Any] = {
            "model": self._settings.openrouter_model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_output_tokens,
            "temperature": 0,
        }
        if output_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "output",
                    "strict": True,
                    "schema": output_schema,
                },
            }
        url = f"{self._settings.resolved_openrouter_base_url}{OPENROUTER_COMPLETIONS_PATH}"
        keys = self._settings.openrouter_api_key_values
        if not keys:
            raise ProviderError("openrouter api key is not configured")
        last_status: int | None = None
        key_index = 0
        attempt = 0
        while attempt <= MAX_PROVIDER_RETRIES:
            try:
                response = await self._client.post(
                    url,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {keys[key_index]}",
                        "Content-Type": "application/json",
                    },
                    timeout=timeout_s,
                )
            except httpx.TimeoutException as error:
                raise ProviderTimeoutError(
                    f"openrouter timed out after {timeout_s}s: {error}",
                    retry_count=attempt,
                ) from error
            except httpx.HTTPError as error:
                raise ProviderError(
                    f"openrouter transport error: {error}", retry_count=attempt
                ) from error
            if (
                response.status_code in CREDENTIAL_FALLBACK_STATUSES
                and key_index + 1 < len(keys)
                and attempt < MAX_PROVIDER_RETRIES
            ):
                key_index += 1
                attempt += 1
                continue
            if response.status_code in RETRYABLE_STATUSES:
                if attempt < MAX_PROVIDER_RETRIES:
                    last_status = response.status_code
                    await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
                    attempt += 1
                    continue
                raise ProviderError(
                    f"openrouter returned {response.status_code} after retries",
                    retry_count=MAX_PROVIDER_RETRIES,
                )
            if response.status_code != 200:
                raise ProviderError(
                    f"openrouter returned {response.status_code}",
                    retry_count=attempt,
                )
            try:
                body = OpenRouterCompletionResponse.model_validate(response.json())
            except ValueError as error:
                raise ProviderError(
                    "openrouter returned a malformed JSON body",
                    retry_count=attempt,
                ) from error
            text = body.choices[0].message.content if body.choices else ""
            return CompletionResult(
                text=text,
                prompt_tokens=body.usage.prompt_tokens,
                completion_tokens=body.usage.completion_tokens,
                cached_tokens=(
                    body.usage.prompt_tokens_details.cached_tokens
                    if body.usage.prompt_tokens_details
                    else 0
                ),
                provider=self.provider,
                model=self.model,
                prompt_id=prompt_id,
                latency_ms=int((time.monotonic() - started) * 1000),
                ttft_ms=None,
                retry_count=attempt,
            )
        raise ProviderError(
            f"openrouter returned {last_status} after retries",
            retry_count=MAX_PROVIDER_RETRIES,
        )
