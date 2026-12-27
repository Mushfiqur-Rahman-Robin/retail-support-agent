"""Unit tests for the dynamic configured CORS origin collection (ED-68)."""

import pytest

from src.api.cors import ConfiguredCorsOrigins
from src.config import get_settings


def test_configured_cors_origins_collection_reads_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:8000,https://assignment.mushfiqurrahmanrobin.com",
    )
    get_settings.cache_clear()
    try:
        origins = ConfiguredCorsOrigins()
        assert "http://localhost:8000" in origins
        assert "https://assignment.mushfiqurrahmanrobin.com" in origins
        assert "*" not in origins
        assert "" not in origins
        assert list(origins) == [
            "http://localhost:8000",
            "https://assignment.mushfiqurrahmanrobin.com",
        ]
        assert len(origins) == 2
        assert origins[0] == "http://localhost:8000"
        assert origins[0:2] == (
            "http://localhost:8000",
            "https://assignment.mushfiqurrahmanrobin.com",
        )
    finally:
        get_settings.cache_clear()
