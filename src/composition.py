"""Application composition root (ED-42).

This module is the single wiring point: it builds the database engine, the
Redis client, the provider HTTP client and the model-agnostic LLM pair from
typed settings. The api module calls into it instead of importing provider
adapters or infrastructure internals directly (ARCHITECTURE Section 4).
"""

from dataclasses import dataclass

import httpx
import redis.asyncio as redis
from sqlalchemy.ext.asyncio import AsyncEngine

from src.config import Settings
from src.config.enums import LlmProvider, MediaProvider
from src.domain.ports import (
    AsrPort,
    CompletionPort,
    EmbeddingPort,
    LlmPort,
    VisionPort,
)
from src.infrastructure.database import build_engine
from src.infrastructure.payments_adapter import PaymentsClient
from src.infrastructure.redis_client import build_redis_client
from src.infrastructure.usage_repository import UsageRepository
from src.llm.asr_adapter import OpenAiCompatibleAsrAdapter
from src.llm.client import LlmClient
from src.llm.embeddings_adapter import GeminiEmbeddingsAdapter
from src.llm.gemini_adapter import GeminiAdapter
from src.llm.media_chain import (
    OpenRouterGeminiAsrAdapter,
    OpenRouterGeminiVisionAdapter,
)
from src.llm.openrouter_adapter import OpenRouterAdapter
from src.llm.vision_adapter import OpenAiCompatibleVisionAdapter


@dataclass
class ApplicationRuntime:
    """Process wide resources owned for the application lifespan."""

    settings: Settings
    engine: AsyncEngine
    redis: redis.Redis | None
    provider_client: httpx.AsyncClient
    llm_client: LlmPort
    embeddings_adapter: EmbeddingPort
    payments_client: PaymentsClient
    vision_client: VisionPort
    asr_client: AsrPort


def build_provider_pair(
    settings: Settings,
    provider_client: httpx.AsyncClient,
) -> tuple[CompletionPort, CompletionPort]:
    """Return the configured primary and fallback adapters (ED-07)."""
    openrouter = OpenRouterAdapter(settings, provider_client)
    gemini = GeminiAdapter(settings, provider_client)
    if settings.default_llm_provider is LlmProvider.OPENROUTER:
        return openrouter, gemini
    if settings.default_llm_provider is LlmProvider.GEMINI:
        return gemini, openrouter
    raise ValueError(
        f"DEFAULT_LLM_PROVIDER {settings.default_llm_provider.value!r} has no "
        "configured adapter in v1 (ED-07)"
    )


def build_vision_client(
    settings: Settings, provider_client: httpx.AsyncClient
) -> VisionPort:
    """Build the configured vision adapter or OpenRouter-Gemini chain (ED-63)."""
    if settings.vision_provider is MediaProvider.OPENAI_COMPATIBLE:
        return OpenAiCompatibleVisionAdapter(settings, provider_client)
    return OpenRouterGeminiVisionAdapter(settings, provider_client)


def build_asr_client(settings: Settings, provider_client: httpx.AsyncClient) -> AsrPort:
    """Build the configured speech adapter or OpenRouter-Gemini chain (ED-63)."""
    if settings.asr_provider is MediaProvider.OPENAI_COMPATIBLE:
        return OpenAiCompatibleAsrAdapter(settings, provider_client)
    return OpenRouterGeminiAsrAdapter(settings, provider_client)


def build_runtime(settings: Settings) -> ApplicationRuntime:
    """Build the full application runtime from typed settings only."""
    engine = build_engine(settings)
    redis_client = build_redis_client(settings) if settings.redis_url else None
    provider_client = httpx.AsyncClient()
    primary, fallback = build_provider_pair(settings, provider_client)
    llm_client = LlmClient(
        primary,
        fallback,
        settings,
        UsageRepository(engine),
    )
    embeddings_adapter = GeminiEmbeddingsAdapter(settings, provider_client)
    payments_client = PaymentsClient(settings, provider_client)
    vision_client = build_vision_client(settings, provider_client)
    asr_client = build_asr_client(settings, provider_client)
    return ApplicationRuntime(
        settings=settings,
        engine=engine,
        redis=redis_client,
        provider_client=provider_client,
        llm_client=llm_client,
        embeddings_adapter=embeddings_adapter,
        payments_client=payments_client,
        vision_client=vision_client,
        asr_client=asr_client,
    )


async def close_runtime(runtime: ApplicationRuntime) -> None:
    """Dispose every resource the runtime owns, in reverse order."""
    await runtime.engine.dispose()
    if runtime.redis is not None:
        await runtime.redis.aclose()
    await runtime.provider_client.aclose()
