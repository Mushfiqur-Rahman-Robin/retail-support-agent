"""Staff request authentication and role dependencies (FR-26, EC-S-07)."""

from fastapi import Request

from src.api.errors import ApiError
from src.config import Settings, get_settings
from src.config.enums import StaffRole
from src.staff import (
    LoginRateLimiter,
    SessionRevocationStore,
    StaffAuthenticationError,
    StaffPrincipal,
    principal_from_token,
    role_allows,
)


def bearer_or_cookie_token(request: Request) -> str | None:
    """Read the session token from a bearer header or the session cookie."""
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return token
    cookie_token = request.cookies.get("staff_session")
    return cookie_token or None


def login_rate_limiter(request: Request) -> LoginRateLimiter:
    """Return the process login rate limiter configured at startup."""
    limiter = getattr(request.app.state, "login_rate_limiter", None)
    if isinstance(limiter, LoginRateLimiter):
        return limiter
    limiter = LoginRateLimiter(getattr(request.app.state, "redis", None))
    request.app.state.login_rate_limiter = limiter
    return limiter


def session_revocation_store(request: Request) -> SessionRevocationStore:
    """Return the process session revocation store configured at startup."""
    store = getattr(request.app.state, "session_revocation", None)
    if isinstance(store, SessionRevocationStore):
        return store
    store = SessionRevocationStore(getattr(request.app.state, "redis", None))
    request.app.state.session_revocation = store
    return store


async def authenticate_request(
    request: Request,
    minimum_role: StaffRole | None = None,
) -> StaffPrincipal:
    """Resolve and authorize the current staff principal.

    Missing or invalid credentials return 401 unauthorized, insufficient role
    returns 403 forbidden, and a revoked session is unauthorized (EC-S-07).
    """
    token = bearer_or_cookie_token(request)
    if token is None:
        raise ApiError("unauthorized", ["staff session required"])
    settings: Settings = get_settings()
    try:
        principal = principal_from_token(settings, token)
    except StaffAuthenticationError:
        raise ApiError("unauthorized", ["staff session is not valid"]) from None
    if await session_revocation_store(request).is_revoked(principal.jti):
        raise ApiError("unauthorized", ["staff session was revoked"])
    if minimum_role is not None and not role_allows(principal.role, minimum_role):
        raise ApiError(
            "forbidden",
            [f"role {principal.role.value} cannot access this resource"],
        )
    return principal


def client_key(request: Request) -> str:
    """Resolve a stable client key for login rate limiting."""
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"
