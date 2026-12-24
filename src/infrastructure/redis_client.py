"""Redis client factory (ED-20).

The api composition root requests the client here instead of building it
with inline literals: the timeouts are named constants with their source,
and the client type stays the redis-py async client.
"""

import redis.asyncio as redis

from src.config import Settings

REDIS_SOCKET_TIMEOUT_S: float = 2.0
"""Socket and connect timeout for health and cache calls (SPEC 14 fail fast)."""


def build_redis_client(settings: Settings) -> redis.Redis:
    """Build the async Redis client when a URL is configured."""
    return redis.from_url(
        settings.redis_url,
        socket_timeout=REDIS_SOCKET_TIMEOUT_S,
        socket_connect_timeout=REDIS_SOCKET_TIMEOUT_S,
    )
