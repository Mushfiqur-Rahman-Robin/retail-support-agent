"""Redis role implementations for the hot path (ED-20, ED-32, ED-33)."""

from src.cache.dedup_marker import DEDUP_MARKER_TTL_SECONDS, DedupMarker
from src.cache.rate_limit import (
    InProcessTokenBucket,
    RateLimitDecision,
    TokenBucketRateLimiter,
)
from src.cache.semantic_cache import (
    DEFAULT_EMBEDDING_MODEL,
    CacheEntry,
    SemanticCache,
    SemanticCacheHit,
    cosine_similarity,
    is_cacheable_generic_answer,
    is_cacheable_personalized_content,
)

__all__ = [
    "DEDUP_MARKER_TTL_SECONDS",
    "DEFAULT_EMBEDDING_MODEL",
    "CacheEntry",
    "DedupMarker",
    "InProcessTokenBucket",
    "RateLimitDecision",
    "SemanticCache",
    "SemanticCacheHit",
    "TokenBucketRateLimiter",
    "cosine_similarity",
    "is_cacheable_generic_answer",
    "is_cacheable_personalized_content",
]
