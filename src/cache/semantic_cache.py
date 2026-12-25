"""Semantic cache for generic policy answers (ED-32, SPEC Section 13).

Redis namespace keys carry tenant, policy version and embedding model, so a
policy bump makes every prior entry unreachable instantly. Only generic
policy answers are stored: anything carrying a phone, order id, refund state
or conversation state is never cached (EC-Y-19). Every Redis or embedding
failure degrades to a cache miss and never breaks the reply path.
"""

import asyncio
import hashlib
import json
import math
import re
import time
from collections.abc import AsyncIterator
from typing import Protocol, cast

import redis.asyncio as redis
from pydantic import BaseModel, ConfigDict, Field

from src.config import Settings
from src.domain.ports import EmbeddingPort, EmbeddingResult
from src.observability import get_logger

logger = get_logger(__name__)

DEFAULT_EMBEDDING_MODEL: str = "gemini-embedding-001"
"""Default embedding model when EMBEDDING_MODEL is not configured."""

CACHE_KEY_PREFIX: str = "cache"
CACHE_INDEX_PREFIX: str = "cache:idx"
CACHE_TENANT_INDEX_PREFIX: str = "cache:tidx"
CACHE_HASH_LENGTH: int = 32
"""Truncated sha256 length keeps cache keys bounded."""

PHONE_IN_TEXT_PATTERN: re.Pattern[str] = re.compile(r"(?:\+?880|0)1[3-9]\d{8}")
ORDER_ID_PATTERN: re.Pattern[str] = re.compile(r"\bORD-\d+\b", re.IGNORECASE)
REFUND_STATE_PATTERN: re.Pattern[str] = re.compile(
    r"\b(awaiting_confirmation|pending_approval|auto_approved|provider_pending|"
    r"provider_unknown|idempotency_key|action_request|approved|rejected|"
    r"lapsed|succeeded|failed)\b",
    re.IGNORECASE,
)
UUID_PATTERN: re.Pattern[str] = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)


class RedisCacheClient(Protocol):
    """The typed subset of the Redis client the semantic cache uses."""

    async def zrange(
        self,
        name: str,
        start: int,
        end: int,
    ) -> list[bytes | str]:
        """Return sorted set members by rank range."""
        _ = (name, start, end)
        raise NotImplementedError

    async def get(self, name: str) -> bytes | str | None:
        """Read one string key."""
        ...

    async def set(
        self,
        name: str,
        value: str,
        *,
        ex: int,
    ) -> object:
        """Write one string key with a TTL."""
        _ = (name, value, ex)
        raise NotImplementedError

    async def zadd(self, name: str, mapping: dict[str, float]) -> object:
        """Add scored members to a sorted set."""
        ...

    async def expire(self, name: str, time: int) -> object:
        """Set key TTL."""
        ...

    async def zcard(self, name: str) -> int:
        """Count members in a sorted set."""
        ...

    async def zrem(self, name: str, *values: str) -> object:
        """Remove members from a sorted set."""
        ...

    async def delete(
        self,
        *names: str,
    ) -> int:
        """Delete string keys."""
        _ = names
        raise NotImplementedError

    def scan_iter(self, match: str) -> AsyncIterator[bytes | str]:
        """Iterate keys matching a glob pattern."""
        ...


class CacheEntry(BaseModel):
    """One cached generic policy answer with its embedding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    question: str = Field(min_length=1)
    language: str = Field(min_length=1)
    reply: str = Field(min_length=1)
    embedding: tuple[float, ...] = Field(min_length=1)
    created_at: float = Field(ge=0)


class SemanticCacheHit(BaseModel):
    """One cache hit returned to the pipeline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reply: str
    similarity: float = Field(ge=0, le=1)
    entry: CacheEntry


def cosine_similarity(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    """Return cosine similarity in [0, 1], or 0 for degenerate vectors."""
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (left_norm * right_norm)))


def is_cacheable_personalized_content(text: str) -> bool:
    """Whether text carries personalized or stateful content that never caches."""
    return bool(
        PHONE_IN_TEXT_PATTERN.search(text)
        or ORDER_ID_PATTERN.search(text)
        or UUID_PATTERN.search(text)
        or REFUND_STATE_PATTERN.search(text)
    )


def is_cacheable_generic_answer(question: str, reply: str) -> bool:
    """Only generic policy answers without personal data or state may cache."""
    return not (
        is_cacheable_personalized_content(question)
        or is_cacheable_personalized_content(reply)
    )


class SemanticCache:
    """Tenant and policy version namespaced semantic cache on Redis."""

    def __init__(
        self,
        redis_client: redis.Redis | None,
        settings: Settings,
        embedding_port: EmbeddingPort | None,
        *,
        bypass: bool = False,
    ) -> None:
        """Wire Redis, typed settings, embedding adapter and the test bypass."""
        self._redis = (
            cast(RedisCacheClient, redis_client) if redis_client is not None else None
        )
        self._settings = settings
        self._embeddings = embedding_port
        self._bypass = bypass

    @property
    def embedding_model(self) -> str:
        """The effective embedding model used in cache keys."""
        if self._settings.embedding_model:
            return self._settings.embedding_model
        return DEFAULT_EMBEDDING_MODEL

    def namespace(self, tenant_code: str, policy_version_id: int) -> str:
        """Build the Redis namespace prefix for one tenant policy version."""
        return (
            f"{CACHE_KEY_PREFIX}:{tenant_code}:{policy_version_id}:"
            f"{self.embedding_model}"
        )

    def namespace_index_key(self, tenant_code: str, policy_version_id: int) -> str:
        """Build the sorted set key tracking entries inside one namespace."""
        return (
            f"{CACHE_INDEX_PREFIX}:{tenant_code}:{policy_version_id}:"
            f"{self.embedding_model}"
        )

    def tenant_index_key(self, tenant_code: str) -> str:
        """Build the sorted set key tracking every entry for one tenant."""
        return f"{CACHE_TENANT_INDEX_PREFIX}:{tenant_code}"

    def entry_key(
        self, tenant_code: str, policy_version_id: int, question: str, language: str
    ) -> str:
        """Build the deterministic cache entry key including register."""
        digest = hashlib.sha256(f"{question.strip()}|{language}".encode()).hexdigest()[
            :CACHE_HASH_LENGTH
        ]
        return f"{self.namespace(tenant_code, policy_version_id)}:{digest}"

    async def _embed(
        self,
        question: str,
        tenant_code: str,
        operation: str,
        timeout_s: float | None,
    ) -> EmbeddingResult | None:
        """Embed one cache question within the optional reply budget."""
        if self._embeddings is None:
            return None
        if timeout_s is not None and timeout_s <= 0:
            logger.warning(
                "cache.embedding_failed",
                tenant=tenant_code,
                operation=operation,
                error_type="BudgetExhausted",
            )
            return None
        try:
            if timeout_s is None:
                return await self._embeddings.embed((question,))
            async with asyncio.timeout(timeout_s):
                return await self._embeddings.embed((question,))
        except Exception as error:  # noqa: BLE001 - embedding failure degrades
            logger.warning(
                "cache.embedding_failed",
                tenant=tenant_code,
                operation=operation,
                error_type=type(error).__name__,
            )
            return None

    async def lookup(
        self,
        *,
        tenant_code: str,
        policy_version_id: int,
        question: str,
        language: str,
        timeout_s: float | None = None,
    ) -> SemanticCacheHit | None:
        """Find the most similar generic answer above the threshold."""
        if self._bypass or self._redis is None or self._embeddings is None:
            return None
        if not is_cacheable_generic_answer(question, question):
            return None
        result = await self._embed(question, tenant_code, "lookup", timeout_s)
        if result is None or not result.vectors:
            return None
        query_vector = result.vectors[0]
        index_key = self.namespace_index_key(tenant_code, policy_version_id)
        try:
            raw_keys = cast(list[object], await self._redis.zrange(index_key, 0, -1))
            if not raw_keys:
                return None
            best_hit: SemanticCacheHit | None = None
            for raw_key in raw_keys:
                entry_key = (
                    raw_key.decode("utf-8")
                    if isinstance(raw_key, bytes)
                    else str(raw_key)
                )
                raw_entry = await self._redis.get(entry_key)
                if raw_entry is None:
                    continue
                entry_text = (
                    raw_entry.decode("utf-8")
                    if isinstance(raw_entry, bytes)
                    else str(raw_entry)
                )
                entry = CacheEntry.model_validate(json.loads(entry_text))
                if entry.language != language:
                    continue
                similarity = cosine_similarity(query_vector, entry.embedding)
                if similarity < self._settings.semantic_cache_threshold:
                    continue
                if best_hit is None or similarity > best_hit.similarity:
                    best_hit = SemanticCacheHit(
                        reply=entry.reply, similarity=similarity, entry=entry
                    )
            return best_hit
        except Exception as error:  # noqa: BLE001 - Redis failure degrades to miss
            logger.warning(
                "cache.lookup_failed",
                tenant=tenant_code,
                operation="lookup",
                error_type=type(error).__name__,
            )
            return None

    async def store(
        self,
        *,
        tenant_code: str,
        policy_version_id: int,
        question: str,
        language: str,
        reply: str,
        timeout_s: float | None = None,
    ) -> bool:
        """Embed and store one generic answer under the tenant namespace."""
        if self._bypass or self._redis is None or self._embeddings is None:
            return False
        if not is_cacheable_generic_answer(question, reply):
            return False
        result = await self._embed(question, tenant_code, "store", timeout_s)
        if result is None or not result.vectors:
            return False
        now = time.time()
        entry = CacheEntry(
            question=question,
            language=language,
            reply=reply,
            embedding=result.vectors[0],
            created_at=now,
        )
        entry_key = self.entry_key(tenant_code, policy_version_id, question, language)
        ttl_seconds = self._settings.semantic_cache_ttl_hours * 3600
        try:
            await self._redis.set(entry_key, entry.model_dump_json(), ex=ttl_seconds)
            await self._redis.zadd(
                self.namespace_index_key(tenant_code, policy_version_id),
                {entry_key: now},
            )
            await self._redis.expire(
                self.namespace_index_key(tenant_code, policy_version_id), ttl_seconds
            )
            await self._redis.zadd(self.tenant_index_key(tenant_code), {entry_key: now})
            await self._redis.expire(self.tenant_index_key(tenant_code), ttl_seconds)
            await self._enforce_tenant_cap(tenant_code)
            return True
        except Exception as error:  # noqa: BLE001 - Redis failure degrades safely
            logger.warning(
                "cache.store_failed",
                tenant=tenant_code,
                operation="store",
                error_type=type(error).__name__,
            )
            return False

    async def _enforce_tenant_cap(self, tenant_code: str) -> None:
        """Trim the oldest tenant entries beyond SEMANTIC_CACHE_MAX_PER_TENANT."""
        if self._redis is None:
            return
        tenant_index = self.tenant_index_key(tenant_code)
        while True:
            size = int(await self._redis.zcard(tenant_index))
            if size <= self._settings.semantic_cache_max_per_tenant:
                return
            oldest = cast(list[object], await self._redis.zrange(tenant_index, 0, 0))
            if not oldest:
                return
            raw_key = oldest[0]
            entry_key = (
                raw_key.decode("utf-8") if isinstance(raw_key, bytes) else str(raw_key)
            )
            await self._redis.zrem(tenant_index, entry_key)
            parts = entry_key.split(":")
            if len(parts) >= 5:
                namespace_index = (
                    f"{CACHE_INDEX_PREFIX}:{parts[1]}:{parts[2]}:{parts[3]}"
                )
                await self._redis.zrem(namespace_index, entry_key)
            await self._redis.delete(entry_key)

    async def invalidate_tenant(self, tenant_code: str) -> int:
        """Delete every cached entry and index key for one tenant (ED-32)."""
        if self._redis is None:
            return 0
        deleted = 0
        pattern = f"{CACHE_KEY_PREFIX}:{tenant_code}:*"
        try:
            keys_to_delete: list[str] = []
            async for key in self._redis.scan_iter(match=pattern):
                keys_to_delete.append(
                    key.decode("utf-8") if isinstance(key, bytes) else str(key)
                )
            tenant_index = self.tenant_index_key(tenant_code)
            raw_members = await self._redis.zrange(tenant_index, 0, -1)
            for raw_member in raw_members:
                keys_to_delete.append(
                    raw_member.decode("utf-8")
                    if isinstance(raw_member, bytes)
                    else str(raw_member)
                )
            keys_to_delete.append(tenant_index)
            unique_keys = list(dict.fromkeys(keys_to_delete))
            if unique_keys:
                deleted = int(await self._redis.delete(*unique_keys))
            return deleted
        except Exception as error:  # noqa: BLE001 - namespace key still versions
            logger.warning(
                "cache.invalidation_failed",
                tenant=tenant_code,
                error_type=type(error).__name__,
            )
            return 0
