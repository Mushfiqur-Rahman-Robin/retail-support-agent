"""Safety tests for the local demo activity reset helper."""

import asyncio
import sys
from collections.abc import Callable

import pytest

from scripts import reset_demo_activity as reset_module
from scripts.reset_demo_activity import (
    ACTIVITY_TABLES,
    LOCAL_DATABASE_HOSTS,
    reset_demo_activity,
    validate_reset_target,
)
from src.config import Settings


def test_reset_target_accepts_local_dev_only(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(ENVIRONMENT="dev", POSTGRES_HOST="localhost")
    validate_reset_target(settings)
    compose_host = make_settings(ENVIRONMENT="dev", POSTGRES_HOST="postgres")
    validate_reset_target(compose_host)


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        (
            {
                "ENVIRONMENT": "production",
                "REDIS_URL": "redis://redis:6379/0",
                "STAFF_USERS_JSON": (
                    '[{"username":"admin","role":"admin","active":true,'
                    '"password_hash":"$argon2id$x"}]'
                ),
                "SITE_ACCESS_USERNAME": "site_access_user",
                "SITE_ACCESS_PASSWORD": "d" * 64,
                "CORS_ALLOWED_ORIGINS": ("https://assignment.mushfiqurrahmanrobin.com"),
            },
            "ENVIRONMENT=dev",
        ),
        ({"ENVIRONMENT": "staging"}, "ENVIRONMENT=dev"),
        ({"POSTGRES_HOST": "db.production.example.com"}, "local database host"),
    ],
)
def test_reset_target_rejects_non_local_or_non_dev(
    make_settings: Callable[..., Settings],
    overrides: dict[str, str],
    fragment: str,
) -> None:
    settings = make_settings(**overrides)
    with pytest.raises(RuntimeError, match=fragment):
        validate_reset_target(settings)


def test_reset_refuses_production_before_touching_the_database(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(
        ENVIRONMENT="production",
        REDIS_URL="redis://redis:6379/0",
        STAFF_USERS_JSON=(
            '[{"username":"admin","role":"admin","active":true,'
            '"password_hash":"$argon2id$x"}]'
        ),
        SITE_ACCESS_USERNAME="site_access_user",
        SITE_ACCESS_PASSWORD="d" * 64,
        CORS_ALLOWED_ORIGINS=("https://assignment.mushfiqurrahmanrobin.com"),
    )
    with pytest.raises(RuntimeError, match="ENVIRONMENT=dev"):
        asyncio.run(reset_demo_activity(settings))


def test_activity_allowlist_preserves_seed_and_configuration_tables() -> None:
    protected = {"tenants", "orders", "policy_versions", "staff_users"}
    assert protected.isdisjoint(ACTIVITY_TABLES)
    assert tuple(dict.fromkeys(ACTIVITY_TABLES)) == ACTIVITY_TABLES
    assert "localhost" in LOCAL_DATABASE_HOSTS


def test_main_requires_explicit_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["reset_demo_activity"])
    with pytest.raises(SystemExit):
        reset_module.main()
