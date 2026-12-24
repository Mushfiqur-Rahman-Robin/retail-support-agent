"""The Gemini embeddings adapter for the semantic cache (ED-32, ED-21).

Plain HTTP over httpx against the batchEmbedContents endpoint: no provider
SDK (U-01). Output embeddings are normalized shape vectors the cache
compares by cosine similarity.
"""

import time
from typing import Any

import httpx

from src.config import Settings
from src.domain.ports import EmbeddingResult, ProviderError, ProviderTimeoutError
from src.llm.gemini_adapter import GEMINI_BASE_URL

GEMINI_EMBED_MODEL: str = "gemini-embedding-001"
"""The priced embedding model pinned in the pricing table (ED-07)."""

EMBED_DIMENSIONS: int = 768
"""The reduced embedding dimension configured for the cache."""

EMBEDD_DIMENSIONS: int = 768
"""The reduced embedding dimension configured for the cache."""


class GeminiEmbeddingsAdapter:
    """The embeddings adapter for the cache lookup."""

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
        """The pinned embedding model id."""
        return self._settings.embedding_model or GEMINI_EMBED_MODEL

    async def embed(self, texts: tuple[str, ...]) -> EmbeddingResult:
        """Embed a batch of texts through Gemini direct."""
        started = time.monotonic()
        url = f"{GEMINI_BASE_URL}/models/{self.model}:batchEmbedContents"
        payload: dict[str, Any] = {
            "requests": [
                {
                    "model": f"models/{self.model}",
                    "content": {"parts": [{"text": text}]},
                    "outputDimensionality": EMBED_DIMENSIONS,
                }
                for text in texts
            ]
        }
        try:
            response = await self._client.post(
                url,
                json=payload,
                headers={
                    "x-goog-api-key": self._settings.gemini_api_key.get_secret_value(),
                    "Content-Type": "application/json",
                },
                timeout=10.0,
            )
        except httpx.TimeoutException as error:
            raise ProviderTimeoutError(f"embeddings timed out: {error}") from error
        except httpx.HTTPError as error:
            raise ProviderError(f"embeddings transport error: {error}") from error
        if response.status_code != 200:
            raise ProviderError(f"embeddings returned {response.status_code}")
        body = response.json()
        embeddings = body.get("embeddings", [])
        vectors = tuple(
            tuple(float(value) for value in entry.get("values", []))
            for entry in embeddings
        )
        total_tokens = sum(
            int(entry.get("tokenCount", 0) or 0)
            for entry in body.get("usageMetadata", [])
        )
        return EmbeddingResult(
            vectors=vectors,
            prompt_tokens=total_tokens,
            provider=self.provider,
            model=self.model,
            latency_ms=int((time.monotonic() - started) * 1000),
        )
