"""The Gemini embeddings adapter for the semantic cache (ED-32, ED-21).

Plain HTTP over httpx against the batchEmbedContents endpoint: no provider
SDK (U-01). Responses are parsed into strict typed models, retries are
bounded, and timeouts derive from the configured LLM timeout base.
"""

import asyncio
import time

import httpx

from src.config import Settings
from src.config.enums import LlmProvider
from src.domain.ports import EmbeddingResult, ProviderError, ProviderTimeoutError
from src.llm.gemini_adapter import GEMINI_BASE_URL
from src.llm.provider_schemas import GeminiEmbeddingResponse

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
        if configured_provider not in {None, LlmProvider.GEMINI}:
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
                raise ProviderTimeoutError(
                    f"embeddings timed out after "
                    f"{self._settings.deep_llm_timeout_s}s: {error}"
                ) from error
            except httpx.HTTPError as error:
                raise ProviderError(f"embeddings transport error: {error}") from error
            if (
                response.status_code in RETRYABLE_STATUSES
                and attempt < MAX_PROVIDER_RETRIES
            ):
                last_status = response.status_code
                await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
                continue
            if response.status_code in RETRYABLE_STATUSES:
                raise ProviderError(
                    f"embeddings returned {response.status_code} after retries"
                )
            if response.status_code != 200:
                raise ProviderError(f"embeddings returned {response.status_code}")
            body = GeminiEmbeddingResponse.model_validate(response.json())
            vectors = tuple(entry.values for entry in body.embeddings)
            prompt_tokens = (
                body.usage_metadata.prompt_token_count
                if body.usage_metadata is not None
                else 0
            )
            return EmbeddingResult(
                vectors=vectors,
                prompt_tokens=prompt_tokens,
                provider=self.provider,
                model=self.model,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        raise ProviderError(f"embeddings returned {last_status} after retries")
