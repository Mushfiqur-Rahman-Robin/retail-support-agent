"""Unit tests for the production interface access gate helpers (ED-61)."""

from src.api.site_gate import (
    create_site_access_token,
    safe_next_path,
    should_bypass_site_access,
    verify_site_access_token,
)

SIGNING_KEY = "unit-test-site-access-signing-secret"  # pragma: allowlist secret
DIFFERENT_SIGNING_KEY = "different-signing-key"  # pragma: allowlist secret


def test_token_round_trip_returns_claims() -> None:
    token = create_site_access_token(
        secret=SIGNING_KEY,
        username="site_access_user",
        ttl_seconds=120,
        now=1_000,
    )
    claims = verify_site_access_token(token, secret=SIGNING_KEY, now=1_010)
    assert claims is not None
    assert claims.sub == "site_access_user"
    assert claims.exp == 1_120


def test_expired_tampered_and_wrong_secret_tokens_are_rejected() -> None:
    token = create_site_access_token(
        secret=SIGNING_KEY,
        username="site_access_user",
        ttl_seconds=10,
        now=1_000,
    )
    assert verify_site_access_token(token, secret=SIGNING_KEY, now=1_005) is not None
    assert verify_site_access_token(token, secret=SIGNING_KEY, now=1_011) is None
    assert verify_site_access_token(token + "x", secret=SIGNING_KEY, now=1_005) is None
    assert (
        verify_site_access_token(token, secret=DIFFERENT_SIGNING_KEY, now=1_005) is None
    )
    assert (
        verify_site_access_token("not-a-token", secret=SIGNING_KEY, now=1_005) is None
    )
    assert verify_site_access_token("", secret=SIGNING_KEY, now=1_005) is None


def test_safe_next_path_blocks_open_redirects_and_access_loop() -> None:
    assert safe_next_path("/approvals") == "/approvals"
    assert safe_next_path("/analytics?window=7d") == "/analytics?window=7d"
    assert safe_next_path("https://evil.example") == "/"
    assert safe_next_path("//evil.example") == "/"
    assert safe_next_path("/\\evil.example") == "/"
    assert safe_next_path("/access") == "/"
    assert safe_next_path("/access?next=/approvals") == "/"
    assert safe_next_path("/x\nSet-Cookie: bad") == "/"
    assert safe_next_path("") == "/"


def test_public_paths_keep_machine_interfaces_reachable() -> None:
    assert should_bypass_site_access("/access")
    assert should_bypass_site_access("/health")
    assert should_bypass_site_access("/version")
    assert should_bypass_site_access("/webhook")
    assert should_bypass_site_access("/static/style.css")
    assert should_bypass_site_access("/api/v1/site/session")
    assert should_bypass_site_access("/api/v1/media/images")
    assert not should_bypass_site_access("/")
    assert not should_bypass_site_access("/login")
    assert not should_bypass_site_access("/approvals")
    assert not should_bypass_site_access("/analytics")
    assert not should_bypass_site_access("/policies")
