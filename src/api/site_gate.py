"""Production interface access gate and signed cookie helpers (ED-61).

The owner asked for the deployed HTML interface to sit behind one shared
sign-in so the review URL is not open to random visitors. The gate is
configuration driven: it stays disabled when both keys are empty (local dev
and tests) and is required in production. It signs a compact cookie with a
key derived from the staff session secret, while API, webhook, health,
version and static asset paths stay reachable for the documented automation
and machine interfaces.
"""

import base64
import hashlib
import hmac
import json
import time
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from src.api.deps import client_key, login_rate_limiter
from src.api.errors import ApiError
from src.config import Settings, get_settings
from src.config.enums import Environment
from src.observability import get_logger

logger = get_logger(__name__)

SITE_ACCESS_COOKIE_NAME: str = "site_access"
"""The signed interface access cookie name."""

SITE_ACCESS_COOKIE_PATH: str = "/"
"""The interface access cookie path."""

SITE_ACCESS_KEY_LABEL: bytes = b"site-access-v1"
"""Domain separator so the gate key never equals the staff token key."""

SITE_ACCESS_PUBLIC_PATHS: frozenset[str] = frozenset(
    {"/access", "/health", "/version", "/webhook"}
)
"""Paths reachable without the interface access cookie."""

SITE_ACCESS_PUBLIC_PREFIXES: tuple[str, ...] = ("/static/", "/api/")
"""Static assets and machine APIs keep their own authentication boundaries."""

MAX_NEXT_PATH_CHARS: int = 2048
"""Upper bound on the post login redirect path."""


class SiteAccessClaims(BaseModel):
    """The signed payload stored in the interface access cookie."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sub: str = Field(min_length=1)
    exp: int = Field(gt=0)
    typ: Literal["site"] = "site"


class SiteAccessLoginIn(BaseModel):
    """Strict payload for the shared interface sign-in endpoint."""

    model_config = ConfigDict(extra="forbid", strict=True)

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)
    next: str = Field(default="/", max_length=MAX_NEXT_PATH_CHARS)


def _encode_segment(raw: bytes) -> str:
    """Encode bytes as unpadded URL safe base64."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode_segment(encoded: str) -> bytes:
    """Decode unpadded URL safe base64, raising on malformed input."""
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _signing_key(secret: str) -> bytes:
    """Derive a gate-specific signing key from the staff session secret."""
    return hmac.new(
        secret.encode("utf-8"), SITE_ACCESS_KEY_LABEL, hashlib.sha256
    ).digest()


def _signature(payload: str, secret: str) -> str:
    """Compute the HMAC signature for one encoded gate payload."""
    digest = hmac.new(
        _signing_key(secret), payload.encode("ascii"), hashlib.sha256
    ).digest()
    return _encode_segment(digest)


def create_site_access_token(
    *,
    secret: str,
    username: str,
    ttl_seconds: int,
    now: int | None = None,
) -> str:
    """Create one signed interface access cookie token."""
    issued_at = int(time.time()) if now is None else int(now)
    claims = SiteAccessClaims(sub=username, exp=issued_at + ttl_seconds)
    payload = _encode_segment(
        json.dumps(claims.model_dump(mode="json"), separators=(",", ":")).encode(
            "utf-8"
        )
    )
    return f"{payload}.{_signature(payload, secret)}"


def verify_site_access_token(
    token: str, *, secret: str, now: int | None = None
) -> SiteAccessClaims | None:
    """Verify one interface access token, returning None when invalid."""
    try:
        payload, signature = token.split(".", 1)
    except ValueError:
        return None
    expected = _signature(payload, secret)
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        decoded = _decode_segment(payload).decode("utf-8")
        claims = SiteAccessClaims.model_validate(json.loads(decoded))
    except (ValueError, UnicodeDecodeError):
        return None
    current_time = int(time.time()) if now is None else int(now)
    if claims.exp <= current_time:
        return None
    return claims


def is_site_access_granted(request: Request, settings: Settings) -> bool:
    """Whether a request carries a valid, configured interface cookie."""
    if not settings.site_access_enabled:
        return True
    token = request.cookies.get(SITE_ACCESS_COOKIE_NAME)
    if not token:
        return False
    claims = verify_site_access_token(
        token, secret=settings.staff_session_secret.get_secret_value()
    )
    return claims is not None and claims.sub == settings.site_access_username


def should_bypass_site_access(path: str) -> bool:
    """Whether a request path is outside the HTML interface gate."""
    if path in SITE_ACCESS_PUBLIC_PATHS:
        return True
    return path.startswith(SITE_ACCESS_PUBLIC_PREFIXES)


def safe_next_path(raw: str) -> str:
    """Return a safe local redirect target, falling back to the home page."""
    if (
        not raw
        or not raw.startswith("/")
        or raw.startswith("//")
        or "\\" in raw
        or any(ord(character) < 32 for character in raw)
    ):
        return "/"
    if raw == "/access" or raw.startswith("/access?"):
        return "/"
    return raw[:MAX_NEXT_PATH_CHARS]


def site_access_redirect(
    request: Request, settings: Settings
) -> RedirectResponse | None:
    """Redirect ungated HTML requests to the dedicated access page."""
    if not settings.site_access_enabled:
        return None
    if should_bypass_site_access(request.url.path):
        return None
    if is_site_access_granted(request, settings):
        return None
    target = request.url.path
    if request.url.query:
        target = f"{target}?{request.url.query}"
    location = f"/access?{urlencode({'next': safe_next_path(target)})}"
    return RedirectResponse(url=location, status_code=303)


def build_site_access_routes() -> APIRouter:
    """Build the shared interface sign-in and sign-out API routes."""
    router = APIRouter(prefix="/api/v1/site")

    @router.post("/session")
    async def create_site_session(
        payload: SiteAccessLoginIn, request: Request
    ) -> JSONResponse:
        """Verify the shared credentials and set the signed access cookie."""
        settings = get_settings()
        if not settings.site_access_enabled:
            return JSONResponse(
                status_code=200,
                content={
                    "status": "disabled",
                    "redirect": safe_next_path(payload.next),
                },
            )
        limiter = login_rate_limiter(request)
        rate_key = f"site_access:{client_key(request)}"
        if not await limiter.allow(rate_key):
            logger.warning("site_access.login_rate_limited")
            raise ApiError("rate_limited", ["too many access sign in attempts"])
        expected_username = settings.site_access_username
        expected_password = settings.site_access_password.get_secret_value()
        username_matches = hmac.compare_digest(
            payload.username.encode("utf-8"), expected_username.encode("utf-8")
        )
        password_matches = hmac.compare_digest(
            payload.password.encode("utf-8"), expected_password.encode("utf-8")
        )
        if not (username_matches and password_matches):
            logger.warning("site_access.login_failed")
            raise ApiError("unauthorized", ["invalid username or password"])
        await limiter.reset(rate_key)
        ttl_seconds = settings.staff_session_ttl_minutes * 60
        token = create_site_access_token(
            secret=settings.staff_session_secret.get_secret_value(),
            username=expected_username,
            ttl_seconds=ttl_seconds,
        )
        response = JSONResponse(
            status_code=200,
            content={"status": "ok", "redirect": safe_next_path(payload.next)},
        )
        response.set_cookie(
            key=SITE_ACCESS_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=settings.environment is Environment.PRODUCTION,
            max_age=ttl_seconds,
            path=SITE_ACCESS_COOKIE_PATH,
        )
        logger.info("site_access.login_succeeded")
        return response

    @router.delete("/session")
    async def delete_site_session(request: Request) -> JSONResponse:
        """Clear the interface access cookie and audit the sign out."""
        settings = get_settings()
        if settings.site_access_enabled and not is_site_access_granted(
            request, settings
        ):
            raise ApiError("unauthorized", ["access session required"])
        response = JSONResponse(status_code=200, content={"status": "logged_out"})
        response.delete_cookie(
            key=SITE_ACCESS_COOKIE_NAME,
            path=SITE_ACCESS_COOKIE_PATH,
            secure=settings.environment is Environment.PRODUCTION,
        )
        if settings.site_access_enabled:
            logger.info("site_access.logout_succeeded")
        return response

    return router
