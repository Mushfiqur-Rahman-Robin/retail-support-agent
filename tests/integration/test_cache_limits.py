"""Integration tests for semantic cache, dedup marker and rate limits (CCH-1)."""

import time
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
import redis.asyncio as redis

from src.cache import DedupMarker, SemanticCache, TokenBucketRateLimiter
from src.config import get_settings
from src.domain.ports import EmbeddingResult
from src.infrastructure.redis_client import build_redis_client

pytestmark = pytest.mark.integration


class FakeEmbeddingPort:
    """Deterministic embedding adapter with scripted vectors or failure."""

    def __init__(
        self,
        vectors: dict[str, tuple[float, ...]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.vectors = vectors or {}
        self.error = error
        self.calls: list[tuple[str, ...]] = []

    async def embed(self, texts: tuple[str, ...]) -> EmbeddingResult:
        self.calls.append(texts)
        if self.error is not None:
            raise self.error
        chosen = []
        for text in texts:
            if text in self.vectors:
                chosen.append(self.vectors[text])
            elif "return" in text.lower():
                chosen.append((1.0, 0.0, 0.0))
            elif "delivery" in text.lower():
                chosen.append((0.0, 1.0, 0.0))
            else:
                chosen.append((0.0, 0.0, 1.0))
        return EmbeddingResult(
            vectors=tuple(chosen),
            prompt_tokens=4,
            provider="gemini",
            model="gemini-embedding-001",
            latency_ms=1,
        )


@pytest_asyncio.fixture()
async def redis_client() -> AsyncIterator[redis.Redis]:
    client = build_redis_client(get_settings())
    try:
        yield client
    finally:
        await client.aclose()


async def _clear_cache(redis_client: redis.Redis) -> None:
    keys: list[bytes] = []
    async for key in redis_client.scan_iter(match="cache:*"):
        keys.append(key)
    if keys:
        await redis_client.delete(*keys)


class TestSemanticCacheRedis:
    async def test_store_then_similar_lookup_hits_same_language(
        self, redis_client: redis.Redis
    ) -> None:
        await _clear_cache(redis_client)
        embeddings = FakeEmbeddingPort()
        cache = SemanticCache(redis_client, get_settings(), embeddings)
        stored = await cache.store(
            tenant_code="aurora",
            policy_version_id=2,
            question="what is the return window?",
            language="en",
            reply="Sale items have 3 days and others 10 days.",
        )
        assert stored is True
        hit = await cache.lookup(
            tenant_code="aurora",
            policy_version_id=2,
            question="tell me the return window",
            language="en",
        )
        assert hit is not None
        assert hit.reply == "Sale items have 3 days and others 10 days."
        assert hit.similarity == pytest.approx(1.0)

    async def test_language_mismatch_is_not_served(
        self, redis_client: redis.Redis
    ) -> None:
        await _clear_cache(redis_client)
        cache = SemanticCache(redis_client, get_settings(), FakeEmbeddingPort())
        await cache.store(
            tenant_code="aurora",
            policy_version_id=2,
            question="what is the return window?",
            language="en",
            reply="10 days",
        )
        miss = await cache.lookup(
            tenant_code="aurora",
            policy_version_id=2,
            question="what is the return window?",
            language="bn",
        )
        assert miss is None

    async def test_policy_version_namespace_isolates_entries(
        self, redis_client: redis.Redis
    ) -> None:
        await _clear_cache(redis_client)
        cache = SemanticCache(redis_client, get_settings(), FakeEmbeddingPort())
        await cache.store(
            tenant_code="aurora",
            policy_version_id=2,
            question="what is the return window?",
            language="en",
            reply="10 days",
        )
        miss = await cache.lookup(
            tenant_code="aurora",
            policy_version_id=3,
            question="what is the return window?",
            language="en",
        )
        assert miss is None

    async def test_threshold_boundary_rejects_below_threshold(
        self, redis_client: redis.Redis
    ) -> None:
        await _clear_cache(redis_client)
        embeddings = FakeEmbeddingPort(
            vectors={
                "stored question": (1.0, 0.0),
                "just below": (0.92, 0.39191835884530846),
                "just above": (0.94, 0.3411744421846397),
            }
        )
        cache = SemanticCache(redis_client, get_settings(), embeddings)
        await cache.store(
            tenant_code="aurora",
            policy_version_id=2,
            question="stored question",
            language="en",
            reply="policy reply",
        )
        below = await cache.lookup(
            tenant_code="aurora",
            policy_version_id=2,
            question="just below",
            language="en",
        )
        assert below is None
        above = await cache.lookup(
            tenant_code="aurora",
            policy_version_id=2,
            question="just above",
            language="en",
        )
        assert above is not None

    async def test_personalized_content_never_stored(
        self, redis_client: redis.Redis
    ) -> None:
        await _clear_cache(redis_client)
        embeddings = FakeEmbeddingPort()
        cache = SemanticCache(redis_client, get_settings(), embeddings)
        stored = await cache.store(
            tenant_code="aurora",
            policy_version_id=2,
            question="refund status ORD-2001",
            language="en",
            reply="pending_approval",
        )
        assert stored is False
        assert embeddings.calls == []

    async def test_cap_evicts_oldest_per_tenant(
        self, redis_client: redis.Redis
    ) -> None:
        await _clear_cache(redis_client)
        settings = get_settings().model_copy(
            update={"semantic_cache_max_per_tenant": 2}
        )
        cache = SemanticCache(redis_client, settings, FakeEmbeddingPort())
        for index in range(3):
            await cache.store(
                tenant_code="aurora",
                policy_version_id=2,
                question=f"generic delivery question {index}",
                language="en",
                reply=f"reply {index}",
            )
            time.sleep(0.01)
        count = await redis_client.zcard(cache.tenant_index_key("aurora"))
        assert int(str(count)) == 2

    async def test_invalidate_tenant_makes_entries_unreachable(
        self, redis_client: redis.Redis
    ) -> None:
        await _clear_cache(redis_client)
        cache = SemanticCache(redis_client, get_settings(), FakeEmbeddingPort())
        await cache.store(
            tenant_code="aurora",
            policy_version_id=2,
            question="what is the return window?",
            language="en",
            reply="10 days",
        )
        deleted = await cache.invalidate_tenant("aurora")
        assert deleted >= 1
        miss = await cache.lookup(
            tenant_code="aurora",
            policy_version_id=2,
            question="what is the return window?",
            language="en",
        )
        assert miss is None

    async def test_bypass_flag_disables_cache(self, redis_client: redis.Redis) -> None:
        await _clear_cache(redis_client)
        cache = SemanticCache(
            redis_client, get_settings(), FakeEmbeddingPort(), bypass=True
        )
        assert (
            await cache.store(
                tenant_code="aurora",
                policy_version_id=2,
                question="what is the return window?",
                language="en",
                reply="10 days",
            )
            is False
        )

    async def test_embedding_failure_degrades_to_miss(
        self, redis_client: redis.Redis
    ) -> None:
        await _clear_cache(redis_client)
        embeddings = FakeEmbeddingPort(error=RuntimeError("embedding down"))
        cache = SemanticCache(redis_client, get_settings(), embeddings)
        assert (
            await cache.store(
                tenant_code="aurora",
                policy_version_id=2,
                question="what is the return window?",
                language="en",
                reply="10 days",
            )
            is False
        )
        assert (
            await cache.lookup(
                tenant_code="aurora",
                policy_version_id=2,
                question="what is the return window?",
                language="en",
            )
            is None
        )


class TestRedisMarkerAndLimiter:
    async def test_dedup_marker_sets_short_ttl(self, redis_client: redis.Redis) -> None:
        marker = DedupMarker(redis_client, ttl_seconds=30)
        event_id = f"marker-{uuid.uuid4().hex[:8]}"
        assert await marker.seen("aurora", event_id) is False
        await marker.mark("aurora", event_id)
        assert await marker.seen("aurora", event_id) is True
        ttl = await redis_client.ttl(f"dedup:aurora:{event_id}")
        assert 0 < int(str(ttl)) <= 30

    async def test_rate_limiter_shared_bucket_trips_429_condition(
        self, redis_client: redis.Redis
    ) -> None:
        phone = f"+88017{int(time.time() * 1000) % 100000000:08d}"
        first_limiter = TokenBucketRateLimiter(redis_client, per_hour=1, burst=2)
        second_limiter = TokenBucketRateLimiter(redis_client, per_hour=1, burst=2)
        assert (await first_limiter.check(phone)).allowed is True
        assert (await first_limiter.check(phone)).allowed is True
        denied = await second_limiter.check(phone)
        assert denied.allowed is False
        assert denied.retry_after_seconds >= 1

    async def test_rate_limiter_redis_error_falls_back_locally(self) -> None:
        class BrokenRedis:
            async def eval(self, *args: object, **kwargs: object) -> object:
                raise ConnectionError("redis down")

        limiter = TokenBucketRateLimiter(None, per_hour=30, burst=1)
        limiter._redis = BrokenRedis()
        assert (await limiter.check("+8801711000001")).allowed is True
        assert (await limiter.check("+8801711000001")).allowed is False


class TestRateLimitApi:
    def test_webhook_returns_429_rate_limited_with_polite_note(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from fastapi.testclient import TestClient

        from src.api.main import create_app
        from tests.integration.conftest import OfflineLlmClient

        monkeypatch.setenv("RATE_LIMIT_PER_HOUR", "1")
        monkeypatch.setenv("RATE_LIMIT_BURST", "1")
        get_settings.cache_clear()
        application = create_app()
        phone = f"+88018{int(time.time() * 1000) % 100000000:08d}"
        event_id = f"rl-{uuid.uuid4().hex[:10]}"
        payload = {
            "event_id": event_id,
            "tenant": "aurora",
            "from": phone,
            "seq": 1,
            "sent_at": "2026-12-21T10:00:00+06:00",
            "text": "hello",
        }
        try:
            with TestClient(application) as client:
                application.state.llm_client = OfflineLlmClient()
                first = client.post("/webhook", json=payload)
                assert first.status_code == 200, first.text
                second_payload = dict(payload)
                second_payload["event_id"] = f"rl2-{uuid.uuid4().hex[:10]}"
                second = client.post("/webhook", json=second_payload)
                assert second.status_code == 429
                body = second.json()
                assert body["error"] == "rate_limited"
                assert body["details"]
        finally:
            get_settings.cache_clear()
