"""The Gemini embeddings adapter for the semantic cache (ED-32, ED-21).

Plain HTTP over httpx against the batchEmbedContents endpoint: no provider
SDK (U-01). Responses are parsed into strict typed models, retries are
bounded, and timeouts derive from the configured LLM timeout base.
"""

import asyncio
import time
from decimal import Decimal
from typing import Literal

import httpx

from src.config import Settings
from src.config.enums import LlmProvider
from src.config.pricing import cost_usd, find_pricing, round_usd_cost
from src.domain.ports import (
    EmbeddingResult,
    LlmUsageRecord,
    ProviderError,
    ProviderTimeoutError,
)
from src.llm.gemini_adapter import GEMINI_BASE_URL
from src.llm.provider_schemas import GeminiEmbeddingResponse
from src.observability.telemetry import get_current_telemetry

DEFAULT_GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
"""The priced embedding model pinned in the pricing table (ED-07)."""

EMBED_DIMENSIONS: int = 768
"""The reduced embedding dimension configured for the cache."""

MAX_PROVIDER_RETRIES: int = 2
"""Bounded retries on 429 and 5xx (U-05)."""

RETRY_BACKOFF_SECONDS: float = 0.5
"""Base backoff between provider retries, doubled per attempt (U-05)."""

RETRYABLE_STATUSES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})


class GeminiEmbeddingsAdapter:
    """The embeddings adapter for the cache lookup."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        """Wire the typed settings and the injected HTTP client (the seam)."""
        configured_provider = settings.embedding_provider
        if (
            configured_provider is not None
            and configured_provider is not LlmProvider.GEMINI
        ):
            raise ValueError(
                "EMBEDDING_PROVIDER "
                f"{configured_provider.value!r} has no embeddings adapter in v1: "
                "Gemini is the configured embeddings provider (ED-07)"
            )
        self._settings = settings
        self._client = client

    @property
    def provider(self) -> str:
        """The provider identifier recorded on usage rows."""
        return LlmProvider.GEMINI.value

    @property
    def model(self) -> str:
        """The pinned embedding model id."""
        return self._settings.embedding_model or DEFAULT_GEMINI_EMBEDDING_MODEL

    async def embed(self, texts: tuple[str, ...]) -> EmbeddingResult:
        """Embed a batch of texts through Gemini direct."""
        started = time.monotonic()
        url = f"{GEMINI_BASE_URL}/models/{self.model}:batchEmbedContents"
        payload: dict[str, object] = {
            "requests": [
                {
                    "model": f"models/{self.model}",
                    "content": {"parts": [{"text": text}]},
                    "outputDimensionality": EMBED_DIMENSIONS,
                }
                for text in texts
            ]
        }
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
                    timeout=self._settings.deep_llm_timeout_s,
                )
            except httpx.TimeoutException as error:
                self._record_embedding_failure("timeout", attempt, started)
                raise ProviderTimeoutError(
                    f"embeddings timed out after "
                    f"{self._settings.deep_llm_timeout_s}s: {error}",
                    retry_count=attempt,
                ) from error
            except httpx.HTTPError as error:
                self._record_embedding_failure("failed", attempt, started)
                raise ProviderError(
                    f"embeddings transport error: {error}", retry_count=attempt
                ) from error
            if (
                response.status_code in RETRYABLE_STATUSES
                and attempt < MAX_PROVIDER_RETRIES
            ):
                last_status = response.status_code
                await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
                continue
            if response.status_code in RETRYABLE_STATUSES:
                self._record_embedding_failure("failed", MAX_PROVIDER_RETRIES, started)
                raise ProviderError(
                    f"embeddings returned {response.status_code} after retries",
                    retry_count=MAX_PROVIDER_RETRIES,
                )
            if response.status_code != 200:
                self._record_embedding_failure("failed", attempt, started)
                raise ProviderError(
                    f"embeddings returned {response.status_code}",
                    retry_count=attempt,
                )
            try:
                body = GeminiEmbeddingResponse.model_validate(response.json())
            except ValueError as error:
                self._record_embedding_failure("failed", attempt, started)
                raise ProviderError(
                    "embeddings returned a malformed JSON body",
                    retry_count=attempt,
                ) from error
            vectors = tuple(entry.values for entry in body.embeddings)
            prompt_tokens = (
                body.usage_metadata.prompt_token_count
                if body.usage_metadata is not None
                else 0
            )
            latency_ms = int((time.monotonic() - started) * 1000)
            result = EmbeddingResult(
                vectors=vectors,
                prompt_tokens=prompt_tokens,
                provider=self.provider,
                model=self.model,
                latency_ms=latency_ms,
            )
            self._record_embedding_usage(result, attempt)
            return result
        raise ProviderError(
            f"embeddings returned {last_status} after retries",
            retry_count=MAX_PROVIDER_RETRIES,
        )

    def _record_embedding_failure(
        self,
        outcome: Literal["failed", "timeout"],
        retry_count: int,
        started: float,
    ) -> None:
        """Buffer a failed or timed out embedding call when telemetry is on."""
        telemetry = get_current_telemetry()
        if telemetry is None:
            return
        telemetry.record_usage(
            LlmUsageRecord(
                prompt_id="embedding",
                prompt_version="v1",
                provider=self.provider,
                model=self.model,
                prompt_tokens=0,
                completion_tokens=0,
                cached_tokens=0,
                cost_usd=Decimal("0"),
                latency_ms=int((time.monotonic() - started) * 1000),
                ttft_ms=None,
                retry_count=retry_count,
                outcome=outcome,
            )
        )

    def _record_embedding_usage(
        self, result: EmbeddingResult, retry_count: int
    ) -> None:
        """Buffer one embedding call's usage when telemetry is active."""
        telemetry = get_current_telemetry()
        if telemetry is None:
            return
        pricing = find_pricing(LlmProvider.GEMINI, result.model)
        if pricing is None:
            raise ProviderError(
                f"no pricing row for {result.provider}/{result.model}: "
                "costs cannot be recorded"
            )
        cost = round_usd_cost(
            cost_usd(
                pricing,
                result.prompt_tokens,
                cached_tokens=0,
                completion_tokens=0,
            )
        )
        telemetry.record_usage(
            LlmUsageRecord(
                prompt_id="embedding",
                prompt_version="v1",
                provider=result.provider,
                model=result.model,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=0,
                cached_tokens=0,
                cost_usd=cost,
                latency_ms=result.latency_ms,
                ttft_ms=None,
                retry_count=retry_count,
                outcome="succeeded",
            )
        )
