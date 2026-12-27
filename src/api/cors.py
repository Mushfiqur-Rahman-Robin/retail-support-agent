"""Strict browser CORS policy for the HTTP surface (ED-68).

The UI is server rendered and normally calls the same origin. CORS is still
wired with an exact allowlist from Settings so local development origins and
the production subdomain work explicitly while every other origin is denied.
The collection resolves Settings at request time so the application factory
never reads configuration during module import.
"""

from collections.abc import Iterator, Sequence
from typing import overload

from src.config import get_settings

CORS_ALLOW_METHODS: tuple[str, ...] = ("GET", "POST", "DELETE", "OPTIONS")
"""HTTP methods permitted for an allowed cross-origin browser request."""

CORS_ALLOW_HEADERS: tuple[str, ...] = (
    "Authorization",
    "Content-Type",
    "X-Request-ID",
    "X-Webhook-Token",
)
"""Request headers announced to allowed cross-origin browser clients."""

CORS_EXPOSE_HEADERS: tuple[str, ...] = ("X-Request-ID",)
"""Safe response headers exposed to allowed browser clients."""

CORS_PREFLIGHT_MAX_AGE_SECONDS: int = 600
"""Browser preflight cache lifetime in seconds."""


class ConfiguredCorsOrigins(Sequence[str]):
    """Exact CORS origins read from the typed settings at request time."""

    @overload
    def __getitem__(self, index: int) -> str: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[str, ...]: ...

    def __getitem__(self, index: int | slice) -> str | tuple[str, ...]:
        """Return one configured origin or a slice of origins."""
        return get_settings().cors_allowed_origins[index]

    def __contains__(self, origin: object) -> bool:
        """Return whether one exact origin is configured and never wildcard."""
        if origin == "*" or not isinstance(origin, str):
            return False
        return origin in get_settings().cors_allowed_origins

    def __iter__(self) -> Iterator[str]:
        """Iterate the currently configured exact origins."""
        return iter(get_settings().cors_allowed_origins)

    def __len__(self) -> int:
        """Return the number of configured exact origins."""
        return len(get_settings().cors_allowed_origins)
