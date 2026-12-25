"""The Gemini direct completion adapter, the fallback of FR-18 (ED-07, ED-21).

Plain HTTP over httpx against the generativelanguage generateContent
endpoint: no provider SDK (U-01). Bounded retries on retryable statuses,
strict timeouts, cached token usage recorded (U-04).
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
from src.llm.provider_schemas import GeminiGenerateContentResponse

GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta"
"""The Gemini direct API endpoint, verified against the published docs."""

MAX_PROVIDER_RETRIES: int = 2
"""Bounded retries on 429 and 5xx (U-05)."""

RETRY_BACKOFF_SECONDS: float = 0.5
"""Base backoff between provider retries, doubled per attempt (U-05)."""

RETRYABLE_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


class GeminiAdapter:
    """The fallback completion adapter (ED-07)."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        """Wire the typed settings and the injected HTTP client (the seam)."""
        self._settings = settings
        self._client = client

    @property
    def provider(self) -> str:
        """The provider identifier recorded on usage rows."""
        return "gemini"

    @property
    def model(self) -> str:
        """The pinned model id (ED-07)."""
        return self._settings.gemini_model

    async def complete(
        self,
        messages: tuple[ChatMessage, ...],
        prompt_id: str,
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        output_schema: dict[str, object] | None = None,
    ) -> CompletionResult:
        """Complete one prompt through Gemini direct with bounded retries."""
        started = time.monotonic()
        system_parts = [m.content for m in messages if m.role == "system"]
        user_parts = [m.content for m in messages if m.role == "user"]
        generation_config: dict[str, Any] = {
            "maxOutputTokens": max_output_tokens,
            "temperature": 0,
        }
        if output_schema is not None:
            generation_config["responseMimeType"] = "application/json"
        payload: dict[str, Any] = {
            "contents": [
                {"role": "user", "parts": [{"text": part}]} for part in user_parts
            ],
            "generationConfig": generation_config,
        }
        if system_parts:
            payload["systemInstruction"] = {
                "parts": [{"text": "\n".join(system_parts)}]
            }
        url = f"{GEMINI_BASE_URL}/models/{self._settings.gemini_model}:generateContent"
        last_status: int | None = None
        for attempt in range(MAX_PROVIDER_RETRIES + 1):
            try:
                response = await self._client.post(
                    url,
                    json=payload,
                    headers={
                        "x-goog-api-key": self._settings.gemini_api_key.get_secret_value(),
                        "Content-Type": "application/json",
                    },
                    timeout=timeout_s,
                )
            except httpx.TimeoutException as error:
                raise ProviderTimeoutError(
                    f"gemini timed out after {timeout_s}s: {error}",
                    retry_count=attempt,
                ) from error
            except httpx.HTTPError as error:
                raise ProviderError(
                    f"gemini transport error: {error}", retry_count=attempt
                ) from error
            if (
                response.status_code in RETRYABLE_STATUSES
                and attempt < MAX_PROVIDER_RETRIES
            ):
                last_status = response.status_code
                await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
                continue
            if response.status_code in RETRYABLE_STATUSES:
                raise ProviderError(
                    f"gemini returned {response.status_code} after retries",
                    retry_count=MAX_PROVIDER_RETRIES,
                )
            if response.status_code != 200:
                raise ProviderError(
                    f"gemini returned {response.status_code}",
                    retry_count=attempt,
                )
            try:
                body: GeminiGenerateContentResponse = (
                    GeminiGenerateContentResponse.model_validate(response.json())
                )
            except ValueError as error:
                raise ProviderError(
                    "gemini returned a malformed JSON body",
                    retry_count=attempt,
                ) from error
            text = ""
            if body.candidates:
                text = "".join(part.text for part in body.candidates[0].content.parts)
            return CompletionResult(
                text=text,
                prompt_tokens=body.usage_metadata.prompt_token_count,
                completion_tokens=body.usage_metadata.completion_token_count,
                cached_tokens=body.usage_metadata.cached_token_count,
                provider=self.provider,
                model=self.model,
                prompt_id=prompt_id,
                latency_ms=int((time.monotonic() - started) * 1000),
                ttft_ms=None,
                retry_count=attempt,
            )
        raise ProviderError(
            f"gemini returned {last_status} after retries",
            retry_count=MAX_PROVIDER_RETRIES,
        )
