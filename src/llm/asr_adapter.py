"""OpenAI compatible speech transcription adapter (ED-53, ED-21).

Plain HTTP multipart over httpx, no provider SDK. Bounded retries on 429 and
5xx, strict typed response parsing and typed timeouts, matching the rest of
the LLM adapter layer.
"""

import asyncio
import time

import httpx
from pydantic import ValidationError

from src.config import Settings
from src.domain.media import AsrTranscript, MediaProviderError
from src.llm.provider_schemas import OpenAiTranscriptionResponse

MAX_PROVIDER_RETRIES: int = 2
"""Bounded retries on 429 and 5xx (U-05)."""

RETRY_BACKOFF_SECONDS: float = 0.5
"""Base backoff between provider retries, doubled per attempt (U-05)."""

RETRYABLE_STATUSES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})

AUDIO_EXTENSION: dict[str, str] = {
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/ogg": "ogg",
    "audio/webm": "webm",
}


class OpenAiCompatibleAsrAdapter:
    """The configured speech adapter behind AsrPort (ED-53)."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        """Wire typed settings and the shared HTTP client."""
        self._settings = settings
        self._client = client

    @property
    def provider(self) -> str:
        """The provider identifier recorded on the transcript."""
        return self._settings.asr_provider.value

    @property
    def model(self) -> str:
        """The configured speech model id."""
        return self._settings.asr_model

    async def transcribe(
        self,
        *,
        content: bytes,
        media_type: str,
        timeout_s: float,
    ) -> AsrTranscript:
        """Send one bounded audio upload and parse its transcript."""
        api_key = self._settings.effective_asr_api_key
        if not api_key:
            raise MediaProviderError("voice provider is not configured")
        started = time.monotonic()
        extension = AUDIO_EXTENSION.get(media_type, "audio")
        url = f"{self._settings.resolved_asr_base_url}/audio/transcriptions"
        for attempt in range(MAX_PROVIDER_RETRIES + 1):
            try:
                response = await self._client.post(
                    url,
                    data={"model": self.model, "response_format": "json"},
                    files={
                        "file": (
                            f"voice.{extension}",
                            content,
                            media_type,
                        )
                    },
                    headers={"Authorization": f"Bearer {api_key}"},
                    timeout=timeout_s,
                )
            except httpx.TimeoutException as error:
                raise MediaProviderError(
                    f"voice request timed out after {timeout_s}s"
                ) from error
            except httpx.HTTPError as error:
                raise MediaProviderError(
                    f"voice transport error: {type(error).__name__}"
                ) from error
            if (
                response.status_code in RETRYABLE_STATUSES
                and attempt < MAX_PROVIDER_RETRIES
            ):
                await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
                continue
            if response.status_code != 200:
                raise MediaProviderError(
                    f"voice provider returned HTTP {response.status_code}"
                )
            try:
                parsed = OpenAiTranscriptionResponse.model_validate(response.json())
            except (ValueError, ValidationError) as error:
                raise MediaProviderError(
                    "voice provider returned invalid output"
                ) from error
            text = parsed.text.strip()
            if not text:
                raise MediaProviderError("voice provider returned empty text")
            return AsrTranscript(
                text=text,
                provider=self.provider,
                model=self.model,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        raise MediaProviderError("voice provider retries exhausted")
