"""Redis dedup fast path marker under the database authority (EC-M-02).

The events table unique constraint remains the dedup authority. This short
TTL key only lets a redelivery skip the insert attempt; when Redis is down
the intake falls back to the database constraint without losing safety.
"""

import redis.asyncio as redis

from src.observability import get_logger

logger = get_logger(__name__)

DEDUP_MARKER_TTL_SECONDS: int = 600
"""Short marker lifetime, enough to catch immediate redelivery bursts."""


class DedupMarker:
    """A best effort short TTL Redis marker keyed by tenant and event id."""

    def __init__(
        self,
        redis_client: redis.Redis | None,
        ttl_seconds: int = DEDUP_MARKER_TTL_SECONDS,
    ) -> None:
        """Bind the optional Redis client and the marker lifetime."""
        self._redis = redis_client
        self._ttl_seconds = ttl_seconds

    def _key(self, tenant_code: str, event_id: str) -> str:
        """Build the marker key for one tenant scoped event id."""
        return f"dedup:{tenant_code}:{event_id}"

    async def seen(self, tenant_code: str, event_id: str) -> bool:
        """Whether the marker exists; Redis failure degrades to False."""
        if self._redis is None:
            return False
        try:
            return bool(await self._redis.exists(self._key(tenant_code, event_id)))
        except Exception as error:  # noqa: BLE001 - database remains authority
            logger.warning(
                "dedup.marker_failed",
                operation="seen",
                error_type=type(error).__name__,
            )
            return False

    async def mark(self, tenant_code: str, event_id: str) -> None:
        """Set the short TTL marker after the first delivery commits."""
        if self._redis is None:
            return
        try:
            await self._redis.set(
                self._key(tenant_code, event_id),
                "1",
                ex=self._ttl_seconds,
            )
        except Exception as error:  # noqa: BLE001 - database remains authority
            logger.warning(
                "dedup.marker_failed",
                operation="mark",
                error_type=type(error).__name__,
            )
