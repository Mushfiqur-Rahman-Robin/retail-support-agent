"""In-process and Redis backed staff login and session revocation stores."""

import time
from collections import defaultdict

import redis.asyncio as redis

from src.observability import get_logger

logger = get_logger(__name__)

LOGIN_MAX_ATTEMPTS: int = 5
"""Failed or repeated login attempts allowed inside the window."""

LOGIN_WINDOW_SECONDS: int = 300
"""Login rate limit window in seconds."""


class LoginRateLimiter:
    """Rate limit login attempts per key with an in-process fallback (FR-26)."""

    def __init__(self, redis_client: redis.Redis | None) -> None:
        """Bind the optional shared Redis client."""
        self._redis = redis_client
        self._local: dict[str, list[float]] = defaultdict(list)

    def _local_allowed(self, key: str, now: float) -> bool:
        """Window counter used when Redis is unavailable (EC-F-07 degrade)."""
        cutoff = now - LOGIN_WINDOW_SECONDS
        timestamps = [stamp for stamp in self._local[key] if stamp > cutoff]
        if len(timestamps) >= LOGIN_MAX_ATTEMPTS:
            self._local[key] = timestamps
            return False
        timestamps.append(now)
        self._local[key] = timestamps
        return True

    async def allow(self, key: str) -> bool:
        """Check and consume one attempt for a login key."""
        now = time.time()
        if self._redis is not None:
            redis_key = f"login_rate:{key}"
            try:
                count = await self._redis.incr(redis_key)
                if count == 1:
                    await self._redis.expire(redis_key, LOGIN_WINDOW_SECONDS)
                return int(count) <= LOGIN_MAX_ATTEMPTS
            except Exception as error:  # noqa: BLE001 - Redis degradation is documented
                logger.warning(
                    "staff.redis_degraded",
                    operation="login_rate_limit",
                    error_type=type(error).__name__,
                )
        return self._local_allowed(key, now)

    async def reset(self, key: str) -> None:
        """Clear a key after a successful login."""
        self._local.pop(key, None)
        if self._redis is not None:
            try:
                await self._redis.delete(f"login_rate:{key}")
            except Exception as error:  # noqa: BLE001 - Redis degradation is documented
                logger.warning(
                    "staff.redis_degraded",
                    operation="login_rate_limit",
                    error_type=type(error).__name__,
                )


class SessionRevocationStore:
    """Track revoked session ids until their natural expiry (logout support)."""

    def __init__(self, redis_client: redis.Redis | None) -> None:
        """Bind the optional shared Redis client."""
        self._redis = redis_client
        self._local: dict[str, int] = {}

    async def revoke(self, jti: str, expires_at: int) -> None:
        """Mark a session id revoked until its expiry timestamp."""
        ttl = max(1, expires_at - int(time.time()))
        self._local[jti] = expires_at
        if self._redis is not None:
            try:
                await self._redis.set(f"staff_revoked:{jti}", "1", ex=ttl)
            except Exception as error:  # noqa: BLE001 - Redis degradation is documented
                logger.warning(
                    "staff.redis_degraded",
                    operation="login_rate_limit",
                    error_type=type(error).__name__,
                )

    async def is_revoked(self, jti: str) -> bool:
        """Whether the session id has been revoked."""
        now = int(time.time())
        expired_local = [key for key, expiry in self._local.items() if expiry <= now]
        for key in expired_local:
            del self._local[key]
        if jti in self._local:
            return True
        if self._redis is not None:
            try:
                return bool(await self._redis.exists(f"staff_revoked:{jti}"))
            except Exception as error:  # noqa: BLE001 - Redis degradation is documented
                logger.warning(
                    "staff.redis_degraded",
                    operation="session_check",
                    error_type=type(error).__name__,
                )
                return False
        return False
