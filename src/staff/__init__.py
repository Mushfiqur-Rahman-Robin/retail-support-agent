"""Staff package: authentication, sessions, approvals (FR-11, FR-26)."""

from src.staff.auth import (
    ROLE_RANK,
    SESSION_COOKIE_NAME,
    SESSION_COOKIE_PATH,
    SessionClaims,
    StaffAuthenticationError,
    StaffPrincipal,
    authenticate_staff,
    create_session_token,
    issue_session,
    principal_from_token,
    role_allows,
    verify_password,
    verify_session_token,
)
from src.staff.stores import LoginRateLimiter, SessionRevocationStore

__all__ = [
    "ROLE_RANK",
    "SESSION_COOKIE_NAME",
    "SESSION_COOKIE_PATH",
    "LoginRateLimiter",
    "SessionClaims",
    "SessionRevocationStore",
    "StaffAuthenticationError",
    "StaffPrincipal",
    "authenticate_staff",
    "create_session_token",
    "issue_session",
    "principal_from_token",
    "role_allows",
    "verify_password",
    "verify_session_token",
]
