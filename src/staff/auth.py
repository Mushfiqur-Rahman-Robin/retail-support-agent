"""Staff authentication primitives (STF-1, FR-26, ED-25).

Identity verification uses argon2id hashes from configuration, sessions use
an HMAC-SHA256 signed token delivered as an HttpOnly SameSite=Lax cookie and
an Authorization bearer token for the API. Credentials never leave config and
never appear in logs or audit payloads.
"""

import base64
import hashlib
import hmac
import json
import time
from typing import Literal
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pydantic import BaseModel, ConfigDict, Field

from src.config import Settings, StaffUserSpec
from src.config.enums import StaffRole

SESSION_COOKIE_NAME: str = "staff_session"
"""The staff page session cookie name."""

SESSION_COOKIE_PATH: str = "/"
"""The staff session cookie path."""


class StaffAuthenticationError(Exception):
    """Invalid username, password, inactive identity or malformed token."""

    def __init__(self, reason: str = "invalid_credentials") -> None:
        """Store a stable, non-leaky failure reason."""
        super().__init__(reason)
        self.reason = reason


class StaffPrincipal(BaseModel):
    """The authenticated staff identity carried by one request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    username: str = Field(min_length=1)
    role: StaffRole
    tenant_code: str | None = None
    jti: str = Field(min_length=1)
    expires_at: int = Field(gt=0)


class SessionClaims(BaseModel):
    """The signed payload of one staff session token."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sub: str = Field(min_length=1)
    role: StaffRole
    tenant_code: str | None = None
    iat: int = Field(gt=0)
    exp: int = Field(gt=0)
    jti: str = Field(min_length=1)
    typ: Literal["staff"] = "staff"


def _b64url_encode(raw: bytes) -> str:
    """Encode bytes as unpadded URL-safe base64."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    """Decode unpadded URL-safe base64, raising on malformed input."""
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _sign(payload: str, secret: str) -> str:
    """Compute the HMAC-SHA256 signature over the encoded payload."""
    digest = hmac.new(
        secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256
    ).digest()
    return _b64url_encode(digest)


def create_session_token(claims: SessionClaims, secret: str) -> str:
    """Serialize and sign one session token."""
    payload = _b64url_encode(
        json.dumps(claims.model_dump(mode="json"), separators=(",", ":")).encode(
            "utf-8"
        )
    )
    return f"{payload}.{_sign(payload, secret)}"


def verify_session_token(token: str, secret: str) -> SessionClaims:
    """Verify the signature and expiry of one session token."""
    try:
        payload, signature = token.split(".", 1)
    except ValueError as error:
        raise StaffAuthenticationError("malformed_token") from error
    expected = _sign(payload, secret)
    if not hmac.compare_digest(signature, expected):
        raise StaffAuthenticationError("invalid_signature")
    try:
        decoded = _b64url_decode(payload).decode("utf-8")
        claims = SessionClaims.model_validate(json.loads(decoded))
    except (ValueError, UnicodeDecodeError) as error:
        raise StaffAuthenticationError("malformed_token") from error
    now = int(time.time())
    if claims.exp <= now:
        raise StaffAuthenticationError("session_expired")
    if claims.iat > now + 60:
        raise StaffAuthenticationError("malformed_token")
    return claims


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plain password against an argon2id hash, never raising."""
    hasher = PasswordHasher()
    try:
        return bool(hasher.verify(password_hash, password))
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def authenticate_staff(
    settings: Settings, username: str, password: str
) -> StaffUserSpec:
    """Authenticate one staff identity against the configured users."""
    user = settings.staff_users_by_username.get(username)
    if user is None or not user.active:
        raise StaffAuthenticationError("invalid_credentials")
    if not verify_password(user.password_hash.get_secret_value(), password):
        raise StaffAuthenticationError("invalid_credentials")
    return user


def issue_session(
    settings: Settings,
    username: str,
    password: str,
) -> tuple[StaffPrincipal, str]:
    """Verify credentials and issue one signed staff session token."""
    user = authenticate_staff(settings, username, password)
    now = int(time.time())
    expires_at = now + settings.staff_session_ttl_minutes * 60
    jti = uuid4().hex
    claims = SessionClaims(
        sub=user.username,
        role=user.role,
        tenant_code=user.tenant_code,
        iat=now,
        exp=expires_at,
        jti=jti,
    )
    token = create_session_token(
        claims, settings.staff_session_secret.get_secret_value()
    )
    principal = StaffPrincipal(
        username=user.username,
        role=user.role,
        tenant_code=user.tenant_code,
        jti=jti,
        expires_at=expires_at,
    )
    return principal, token


def principal_from_token(settings: Settings, token: str) -> StaffPrincipal:
    """Validate a token and resolve the current configured staff identity."""
    claims = verify_session_token(
        token, settings.staff_session_secret.get_secret_value()
    )
    user = settings.staff_users_by_username.get(claims.sub)
    if user is None or not user.active:
        raise StaffAuthenticationError("inactive_identity")
    return StaffPrincipal(
        username=user.username,
        role=user.role,
        tenant_code=user.tenant_code,
        jti=claims.jti,
        expires_at=claims.exp,
    )


ROLE_RANK: dict[StaffRole, int] = {
    StaffRole.VIEWER: 1,
    StaffRole.APPROVER: 2,
    StaffRole.ADMIN: 3,
}
"""Role hierarchy: admin includes approver, approver includes viewer."""


def role_allows(actual: StaffRole, required: StaffRole) -> bool:
    """Whether the acting role satisfies the endpoint minimum role."""
    return ROLE_RANK[actual] >= ROLE_RANK[required]
