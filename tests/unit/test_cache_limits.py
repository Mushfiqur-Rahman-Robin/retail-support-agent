"""Unit tests for cache primitives and degradation (CCH-1, ED-32, ED-33)."""

from collections.abc import Callable

import pytest

from src.cache import (
    DedupMarker,
    InProcessTokenBucket,
    RateLimitDecision,
    SemanticCache,
    TokenBucketRateLimiter,
    cosine_similarity,
    is_cacheable_generic_answer,
    is_cacheable_personalized_content,
)
from src.config import Settings


def _settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()


class TestCosineSimilarity:
    def test_identical_vectors_score_one(self) -> None:
        assert cosine_similarity((1.0, 2.0, 3.0), (1.0, 2.0, 3.0)) == pytest.approx(1.0)

    def test_orthogonal_vectors_score_zero(self) -> None:
        assert cosine_similarity((1.0, 0.0), (0.0, 1.0)) == 0.0

    def test_zero_vector_scores_zero(self) -> None:
        assert cosine_similarity((0.0, 0.0), (1.0, 1.0)) == 0.0

    def test_mismatched_dimensions_score_zero(self) -> None:
        assert cosine_similarity((1.0, 0.0), (1.0, 0.0, 0.0)) == 0.0

    def test_negative_dot_clamps_to_zero(self) -> None:
        assert cosine_similarity((1.0, 0.0), (-1.0, 0.0)) == 0.0


class TestCacheableContent:
    @pytest.mark.parametrize(
        "text",
        [
            "Call 01711000001 about the order",
            "+8801711000001",
            "status of ORD-2001",
            "my refund is pending_approval",
            "refund succeeded yesterday",
            "action d2f3a1b4-1234-5678-9abc-def012345678",
        ],
    )
    def test_personalized_or_stateful_content_never_caches(self, text: str) -> None:
        assert is_cacheable_personalized_content(text)

    @pytest.mark.parametrize(
        "question,reply",
        [
            (
                "what is the return window for kurti?",
                "Sale items have 3 days and other items 10 days.",
            ),
            (
                "do you deliver outside Dhaka?",
                "Delivery takes 4-6 days outside Dhaka.",
            ),
            (
                "what is the warranty rule?",
                "The warranty is as printed on the box.",
            ),
        ],
    )
    def test_generic_policy_answers_are_cacheable(
        self, question: str, reply: str
    ) -> None:
        assert is_cacheable_generic_answer(question, reply)

    def test_personalized_reply_blocks_cache(self) -> None:
        assert not is_cacheable_generic_answer(
            "what is the return window?", "Your ORD-2001 can be returned in 3 days."
        )


class TestLocalTokenBucket:
    def test_burst_then_deny_with_retry_after(self) -> None:
        bucket = InProcessTokenBucket(per_hour=30, burst=2)
        assert bucket.check("+8801711000001").allowed
        assert bucket.check("+8801711000001").allowed
        denied = bucket.check("+8801711000001")
        assert denied.allowed is False
        assert denied.retry_after_seconds >= 1

    def test_different_keys_have_independent_buckets(self) -> None:
        bucket = InProcessTokenBucket(per_hour=30, burst=1)
        assert bucket.check("a").allowed
        assert not bucket.check("a").allowed
        assert bucket.check("b").allowed


class TestDegradation:
    async def test_semantic_cache_disabled_without_redis_or_embeddings(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        cache = SemanticCache(None, _settings(make_settings), None)
        assert (
            await cache.lookup(
                tenant_code="aurora",
                policy_version_id=2,
                question="return policy",
                language="en",
            )
            is None
        )
        assert (
            await cache.store(
                tenant_code="aurora",
                policy_version_id=2,
                question="return policy",
                language="en",
                reply="10 days",
            )
            is False
        )
        assert await cache.invalidate_tenant("aurora") == 0

    async def test_dedup_marker_noop_without_redis(self) -> None:
        marker = DedupMarker(None)
        await marker.mark("aurora", "e01")
        assert await marker.seen("aurora", "e01") is False

    async def test_rate_limiter_degrades_to_local_bucket(self) -> None:
        limiter = TokenBucketRateLimiter(None, per_hour=30, burst=1)
        first = await limiter.check("+8801711000001")
        second = await limiter.check("+8801711000001")
        assert first == RateLimitDecision(allowed=True)
        assert second.allowed is False
        assert second.retry_after_seconds >= 1
