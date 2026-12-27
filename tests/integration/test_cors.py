"""Integration tests for the strict browser CORS allowlist (ED-68)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from src.api.main import create_app
from src.config import get_settings

pytestmark = pytest.mark.integration

PRODUCTION_ORIGIN = "https://assignment.mushfiqurrahmanrobin.com"
LOCAL_ORIGIN = "http://localhost:8000"
DISALLOWED_ORIGIN = "https://evil.example"


@pytest.fixture()
def cors_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """App lifespan with exact local and production CORS origins configured."""
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        f"{LOCAL_ORIGIN},{PRODUCTION_ORIGIN}",
    )
    get_settings.cache_clear()
    application = create_app()
    try:
        with TestClient(application) as client:
            yield client
    finally:
        get_settings.cache_clear()


def test_allowed_origin_receives_exact_cors_headers(cors_client: TestClient) -> None:
    response = cors_client.get("/version", headers={"Origin": PRODUCTION_ORIGIN})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == PRODUCTION_ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "origin" in response.headers["vary"].lower()
    assert response.headers["x-request-id"]


def test_localhost_origin_is_allowed(cors_client: TestClient) -> None:
    response = cors_client.get("/version", headers={"Origin": LOCAL_ORIGIN})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == LOCAL_ORIGIN


def test_disallowed_origin_receives_no_allow_origin_header(
    cors_client: TestClient,
) -> None:
    response = cors_client.get("/version", headers={"Origin": DISALLOWED_ORIGIN})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_allowed_origin_headers_are_present_on_api_error(
    cors_client: TestClient,
) -> None:
    response = cors_client.get(
        "/api/v1/approvals", headers={"Origin": PRODUCTION_ORIGIN}
    )
    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == PRODUCTION_ORIGIN


def test_preflight_allows_configured_methods_and_headers(
    cors_client: TestClient,
) -> None:
    response = cors_client.options(
        "/webhook",
        headers={
            "Origin": PRODUCTION_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == PRODUCTION_ORIGIN
    assert "POST" in response.headers["access-control-allow-methods"]
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "content-type" in allowed_headers
    assert "authorization" in allowed_headers


def test_preflight_rejects_disallowed_origin(cors_client: TestClient) -> None:
    response = cors_client.options(
        "/webhook",
        headers={
            "Origin": DISALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_empty_allowlist_denies_cross_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    get_settings.cache_clear()
    application = create_app()
    try:
        with TestClient(application) as client:
            response = client.get("/version", headers={"Origin": LOCAL_ORIGIN})
            assert response.status_code == 200
            assert "access-control-allow-origin" not in response.headers
    finally:
        get_settings.cache_clear()
