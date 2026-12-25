"""Unit tests for staff tokens, argon2 verification and role checks (STF-1)."""

import json
import time
from collections.abc import Callable

import pytest
from argon2 import PasswordHasher

from src.config import Settings
from src.config.enums import StaffRole
from src.staff import (
    LoginRateLimiter,
    SessionClaims,
    SessionRevocationStore,
    StaffAuthenticationError,
    create_session_token,
    issue_session,
    principal_from_token,
    role_allows,
    verify_password,
    verify_session_token,
)

LOW_COST_HASHER = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
"""A cheap argon2id hasher for tests only (production defaults stay)."""


def _staff_json(username: str = "amina", role: str = "approver") -> str:
    password_hash = LOW_COST_HASHER.hash("correct horse battery staple")
    return json.dumps(
        [
            {
                "username": username,
                "role": role,
                "active": True,
                "password_hash": password_hash,
                "tenant_code": "aurora",
            }
        ]
    )


def _settings(make_settings: Callable[..., Settings], **overrides: str) -> Settings:
    return make_settings(
        STAFF_USERS_JSON=_staff_json(),
        **overrides,
    )


class TestPasswordAndSessions:
    def test_argon2id_hash_verifies_and_wrong_password_fails(self) -> None:
        password_hash = LOW_COST_HASHER.hash("secret-value")
        assert verify_password(password_hash, "secret-value")
        assert not verify_password(password_hash, "wrong-value")
        assert not verify_password("not-a-hash", "secret-value")

    def test_issue_and_verify_session_round_trip(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        settings = _settings(make_settings)
        principal, token = issue_session(
            settings, "amina", "correct horse battery staple"
        )
        assert principal.username == "amina"
        assert principal.role is StaffRole.APPROVER
        assert principal.tenant_code == "aurora"
        resolved = principal_from_token(settings, token)
        assert resolved.username == "amina"
        assert resolved.role is StaffRole.APPROVER
        assert resolved.jti == principal.jti

    def test_inactive_or_unknown_user_cannot_log_in(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        settings = _settings(make_settings)
        with pytest.raises(StaffAuthenticationError):
            issue_session(settings, "nobody", "correct horse battery staple")
        with pytest.raises(StaffAuthenticationError):
            issue_session(settings, "amina", "wrong")

    def test_tampered_or_expired_token_rejected(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        settings = _settings(make_settings)
        _, token = issue_session(settings, "amina", "correct horse battery staple")
        tampered = token[:-2] + ("aa" if not token.endswith("aa") else "bb")
        with pytest.raises(StaffAuthenticationError):
            verify_session_token(
                tampered, settings.staff_session_secret.get_secret_value()
            )
        expired = SessionClaims(
            sub="amina",
            role=StaffRole.APPROVER,
            tenant_code="aurora",
            iat=int(time.time()) - 1000,
            exp=int(time.time()) - 10,
            jti="expired",
        )
        expired_token = create_session_token(
            expired, settings.staff_session_secret.get_secret_value()
        )
        with pytest.raises(StaffAuthenticationError):
            verify_session_token(
                expired_token, settings.staff_session_secret.get_secret_value()
            )

    def test_wrong_secret_signature_rejected(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        settings = _settings(make_settings)
        _, token = issue_session(settings, "amina", "correct horse battery staple")
        with pytest.raises(StaffAuthenticationError):
            verify_session_token(token, "different-secret")

    def test_role_hierarchy(self) -> None:
        assert role_allows(StaffRole.ADMIN, StaffRole.APPROVER)
        assert role_allows(StaffRole.APPROVER, StaffRole.VIEWER)
        assert not role_allows(StaffRole.VIEWER, StaffRole.APPROVER)
        assert not role_allows(StaffRole.APPROVER, StaffRole.ADMIN)


class TestLoginStore:
    async def test_login_rate_limiter_degrades_in_process(self) -> None:
        limiter = LoginRateLimiter(None)
        results = [await limiter.allow("ip:user") for _ in range(6)]
        assert results[:5] == [True] * 5
        assert results[5] is False
        await limiter.reset("ip:user")
        assert await limiter.allow("ip:user")

    async def test_session_revocation_degrades_in_process(self) -> None:
        store = SessionRevocationStore(None)
        expires = int(time.time()) + 60
        await store.revoke("jti-1", expires)
        assert await store.is_revoked("jti-1")
        assert not await store.is_revoked("jti-2")


class TestStaffSettings:
    def test_optional_tenant_scope_parsed_and_normalized(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        password_hash = LOW_COST_HASHER.hash("pw")
        settings = make_settings(
            STAFF_USERS_JSON=(
                '[{"username":"amina","role":"approver","active":true,'
                f'"password_hash":"{password_hash}","tenant_code":" Aurora "}}]'
            )
        )
        assert settings.staff_users[0].tenant_code == "aurora"
        assert settings.staff_users_by_username["amina"].tenant_code == "aurora"

    def test_staff_user_without_tenant_still_valid(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        password_hash = LOW_COST_HASHER.hash("pw")
        settings = make_settings(
            STAFF_USERS_JSON=(
                '[{"username":"root","role":"admin","active":true,'
                f'"password_hash":"{password_hash}"}}]'
            )
        )
        assert settings.staff_users[0].tenant_code is None
