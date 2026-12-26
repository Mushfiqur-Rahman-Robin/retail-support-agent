"""Integration tests for the shared production interface access gate (ED-61)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.site_gate import SITE_ACCESS_COOKIE_NAME
from src.config import get_settings
from tests.integration.conftest import OfflineLlmClient

pytestmark = pytest.mark.integration

SITE_USERNAME = "site_access_user"
SITE_PASSWORD = "a" * 64  # pragma: allowlist secret - test-only placeholder
SESSION_SIGNING_KEY = "integration-site-gate-signing-secret"  # pragma: allowlist secret


@pytest.fixture()
def gated_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """App lifespan with the interface gate enabled for this test only."""
    monkeypatch.setenv("SITE_ACCESS_USERNAME", SITE_USERNAME)
    monkeypatch.setenv("SITE_ACCESS_PASSWORD", SITE_PASSWORD)
    monkeypatch.setenv("STAFF_SESSION_SECRET", SESSION_SIGNING_KEY)
    get_settings.cache_clear()
    application = create_app()
    offline = OfflineLlmClient()
    try:
        with TestClient(application) as client:
            application.state.llm_client = offline
            yield client
    finally:
        get_settings.cache_clear()


def test_gate_redirects_pages_and_keeps_public_interfaces_reachable(
    gated_client: TestClient,
) -> None:
    for path in ("/", "/login", "/approvals", "/analytics", "/policies"):
        response = gated_client.get(path, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"].startswith("/access?next=")
        assert response.headers.get("cache-control") == "no-store"

    access_page = gated_client.get("/access")
    assert access_page.status_code == 200
    assert "access-form" in access_page.text
    assert "Interface access" in access_page.text

    assert gated_client.get("/health").status_code == 200
    assert gated_client.get("/version").status_code == 200
    css_response = gated_client.get("/static/style.css")
    assert css_response.status_code == 200
    assert "--primary: #0a8f3c;" in css_response.text
    assert "#4f46e5" not in css_response.text


def test_gate_login_cookie_unlocks_pages_and_staff_auth_still_applies(
    gated_client: TestClient,
) -> None:
    wrong = gated_client.post(
        "/api/v1/site/session",
        json={
            "username": SITE_USERNAME,
            "password": "wrong-password",  # pragma: allowlist secret - test-only wrong value
            "next": "/",
        },
    )
    assert wrong.status_code == 401
    assert wrong.json()["error"] == "unauthorized"

    malformed = gated_client.post(
        "/api/v1/site/session",
        json={"username": SITE_USERNAME, "password": SITE_PASSWORD, "extra": True},
    )
    assert malformed.status_code == 400
    assert malformed.json()["error"] == "validation_failed"

    login = gated_client.post(
        "/api/v1/site/session",
        json={
            "username": SITE_USERNAME,
            "password": SITE_PASSWORD,
            "next": "//evil.example",
        },
    )
    assert login.status_code == 200
    assert login.json() == {"status": "ok", "redirect": "/"}
    assert SITE_ACCESS_COOKIE_NAME in gated_client.cookies

    demo = gated_client.get("/")
    assert demo.status_code == 200
    assert "chat-form" in demo.text
    assert 'id="image-input"' in demo.text
    assert 'id="voice-input"' in demo.text
    assert 'id="record-button"' in demo.text
    assert "media-capabilities" in demo.text
    assert 'data-media-max-attachments="2"' in demo.text
    assert 'data-media-max-total-bytes="4000000"' in demo.text
    assert "MB total" in demo.text
    assert "Photo check ready" in demo.text
    assert "Voice message ready" in demo.text

    login_page = gated_client.get("/login")
    assert login_page.status_code == 200
    assert "login-form" in login_page.text

    staff_page = gated_client.get("/approvals")
    assert staff_page.status_code == 401
    assert "Access unavailable" in staff_page.text

    logout = gated_client.delete("/api/v1/site/session")
    assert logout.status_code == 200
    assert logout.json() == {"status": "logged_out"}
    assert SITE_ACCESS_COOKIE_NAME not in gated_client.cookies
    redirected = gated_client.get("/", follow_redirects=False)
    assert redirected.status_code == 303


def test_gate_logout_requires_an_active_gate_session(
    gated_client: TestClient,
) -> None:
    response = gated_client.delete("/api/v1/site/session")
    assert response.status_code == 401
    assert response.json()["error"] == "unauthorized"
