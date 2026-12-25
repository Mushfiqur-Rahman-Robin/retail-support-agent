"""Staff login, logout and their audit records (FR-26, FR-19).

Every login attempt and logout is audited with the acting username. Rate
limits apply before credential verification. Tokens are never logged and
never stored in audit payloads.
"""

from sqlalchemy.ext.asyncio import AsyncEngine

from src.config import Settings
from src.infrastructure.audit_repository import AuditRepository
from src.staff.auth import (
    StaffAuthenticationError,
    StaffPrincipal,
    issue_session,
)
from src.staff.stores import LoginRateLimiter, SessionRevocationStore


class LoginRateLimitedError(Exception):
    """Too many login attempts in the configured window."""


class LoginResult:
    """One successful login with the principal and signed bearer token."""

    def __init__(self, principal: StaffPrincipal, token: str) -> None:
        """Store the authenticated principal and its token."""
        self.principal = principal
        self.token = token


async def record_login_audit(
    engine: AsyncEngine,
    *,
    username: str,
    success: bool,
    tenant_code: str | None = None,
) -> None:
    """Write one login audit row (actor staff, never password material)."""
    async with engine.begin() as connection:
        await AuditRepository(connection).record(
            actor_type="staff",
            actor_id=username[:128],
            action="staff_login_succeeded" if success else "staff_login_failed",
            tenant_code=tenant_code,
            payload={"success": success},
        )


async def login_staff(
    engine: AsyncEngine,
    settings: Settings,
    limiter: LoginRateLimiter,
    *,
    username: str,
    password: str,
    client_key: str = "unknown",
) -> LoginResult:
    """Rate limit, verify credentials, issue a token and audit the attempt."""
    rate_key = f"{client_key}:{username[:128]}"
    if not await limiter.allow(rate_key):
        await record_login_audit(engine, username=username, success=False)
        raise LoginRateLimitedError()
    try:
        principal, token = issue_session(settings, username, password)
    except StaffAuthenticationError:
        await record_login_audit(engine, username=username, success=False)
        raise
    await limiter.reset(rate_key)
    await record_login_audit(
        engine,
        username=principal.username,
        success=True,
        tenant_code=principal.tenant_code,
    )
    return LoginResult(principal=principal, token=token)


async def logout_staff(
    engine: AsyncEngine,
    revocation: SessionRevocationStore,
    principal: StaffPrincipal,
) -> None:
    """Revoke the session id and audit the logout."""
    await revocation.revoke(principal.jti, principal.expires_at)
    async with engine.begin() as connection:
        await AuditRepository(connection).record(
            actor_type="staff",
            actor_id=principal.username,
            action="staff_logout",
            tenant_code=principal.tenant_code,
            payload={"jti": principal.jti},
        )
