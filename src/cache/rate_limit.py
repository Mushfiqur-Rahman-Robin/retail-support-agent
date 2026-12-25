"""Per phone token bucket rate limiting with an in-process fallback (ED-33).

Rate limit defaults come from configuration (30 per hour, burst 5). Redis
holds the shared token bucket atomically through a Lua script; when Redis
is unavailable a conservative in-process token bucket continues to limit
the current worker (EC-F-07).
"""

import math
import time
from dataclasses import dataclass
from typing import Protocol, cast

import redis.asyncio as redis

from src.observability import get_logger

logger = get_logger(__name__)

RATE_LIMIT_KEY_PREFIX: str = "rate"

RATE_BUCKET_LUA: str = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local capacity = tonumber(ARGV[2])
local refill_per_second = tonumber(ARGV[3])
local tokens = tonumber(redis.call('HGET', key, 'tokens'))
local last = tonumber(redis.call('HGET', key, 'last'))
if tokens == nil or last == nil then
  tokens = capacity
  last = now
end
local elapsed = math.max(0, now - last)
tokens = math.min(capacity, tokens + elapsed * refill_per_second)
local allowed = 0
local retry_after = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
else
  retry_after = math.ceil((1 - tokens) / refill_per_second)
end
redis.call('HSET', key, 'tokens', tostring(tokens), 'last', tostring(now))
local ttl = math.ceil(capacity / refill_per_second) + 60
redis.call('EXPIRE', key, ttl)
return {allowed, retry_after}
"""


class RedisEvalClient(Protocol):
    """The typed subset of the Redis client the limiter uses."""

    async def eval(
        self,
        script: str,
        numkeys: int,
        *keys_and_args: object,
    ) -> object:
        """Evaluate a Lua script atomically."""
        _ = (script, numkeys, keys_and_args)
        raise NotImplementedError


@dataclass(frozen=True)
class RateLimitDecision:
    """The outcome of one rate limit check."""

    allowed: bool
    retry_after_seconds: int = 0


class InProcessTokenBucket:
    """Conservative local token bucket used when Redis is unavailable."""

    def __init__(self, per_hour: int, burst: int) -> None:
        """Configure capacity and refill rate from typed settings."""
        self._capacity = float(max(1, burst))
        self._refill_per_second = max(1, per_hour) / 3600.0
        self._buckets: dict[str, tuple[float, float]] = {}

    def check(self, key: str) -> RateLimitDecision:
        """Consume one token from the local bucket for a key."""
        now = time.monotonic()
        tokens, last = self._buckets.get(key, (self._capacity, now))
        elapsed = max(0.0, now - last)
        tokens = min(self._capacity, tokens + elapsed * self._refill_per_second)
        if tokens >= 1.0:
            tokens -= 1.0
            self._buckets[key] = (tokens, now)
            return RateLimitDecision(allowed=True)
        self._buckets[key] = (tokens, now)
        retry_after = math.ceil((1.0 - tokens) / self._refill_per_second)
        return RateLimitDecision(allowed=False, retry_after_seconds=retry_after)


class TokenBucketRateLimiter:
    """Shared Redis token bucket with in-process degradation."""

    def __init__(
        self,
        redis_client: redis.Redis | None,
        per_hour: int,
        burst: int,
    ) -> None:
        """Bind Redis and configure capacity and refill rate."""
        self._redis = (
            cast(RedisEvalClient, redis_client) if redis_client is not None else None
        )
        self._capacity = max(1, burst)
        self._refill_per_second = max(1, per_hour) / 3600.0
        self._local = InProcessTokenBucket(per_hour, burst)

    def _key(self, phone_e164: str) -> str:
        """Build the Redis key for one phone bucket."""
        return f"{RATE_LIMIT_KEY_PREFIX}:{phone_e164}"

    async def check(self, phone_e164: str) -> RateLimitDecision:
        """Consume one token for a phone, degrading to the local bucket."""
        if self._redis is not None:
            try:
                raw_result = await self._redis.eval(
                    RATE_BUCKET_LUA,
                    1,
                    self._key(phone_e164),
                    time.time(),
                    self._capacity,
                    self._refill_per_second,
                )
                if isinstance(raw_result, list):
                    items = cast(list[object], raw_result)
                    if len(items) == 2:
                        return RateLimitDecision(
                            allowed=bool(int(str(items[0]))),
                            retry_after_seconds=int(str(items[1])),
                        )
            except Exception as error:  # noqa: BLE001 - Redis degradation is documented
                logger.warning(
                    "rate_limit.redis_degraded",
                    operation="check",
                    error_type=type(error).__name__,
                )
        return self._local.check(phone_e164)
