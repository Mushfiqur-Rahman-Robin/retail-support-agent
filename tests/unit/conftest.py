"""Shared fixtures for unit tests.

Unit tests are hermetic: no repository ``.env`` file, no compose stack, no
network. The autouse fixture clears every SPEC Section 18 environment variable
and installs the minimal placeholder set that makes ``Settings`` constructible,
so each test starts from a deterministic base and overrides only what it cares
about. Placeholder values are inert fake strings, never real credentials.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from src.config.settings import Settings, get_settings

ENVIRONMENT_KEYS: tuple[str, ...] = (
    "ENVIRONMENT",
    "DEBUG",
    "APP_REVISION",
    "DEFAULT_LLM_PROVIDER",
    "OPENROUTER_API_KEY",
    "OPENROUTER_FALLBACK_API_KEY",
    "OPENROUTER_MODEL",
    "OPENROUTER_BASE_URL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_TRANSCRIBE_MODEL",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "EMBEDDING_PROVIDER",
    "EMBEDDING_MODEL",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "REDIS_URL",
    "DB_POOL_SIZE",
    "DB_MAX_OVERFLOW",
    "PAYMENTS_BASE_URL",
    "PAYMENTS_TIMEOUT_CONNECT_S",
    "PAYMENTS_TIMEOUT_READ_S",
    "REFUND_AUTO_LIMIT_BDT",
    "CONFIRMATION_TTL_SECONDS",
    "CONFIRMATION_AFFIRMATIVES",
    "REORDER_WINDOW_SECONDS",
    "REPLY_LATENCY_BUDGET_S",
    "TOKEN_BUDGET_PER_MESSAGE",
    "WEBHOOK_TEXT_MAX_CHARS",
    "LANGUAGE_CONFIDENCE_FLOOR",
    "BANGLISH_LEXICON",
    "SEMANTIC_CACHE_THRESHOLD",
    "SEMANTIC_CACHE_TTL_HOURS",
    "SEMANTIC_CACHE_MAX_PER_TENANT",
    "RATE_LIMIT_PER_HOUR",
    "RATE_LIMIT_BURST",
    "WEBHOOK_MAX_BODY_BYTES",
    "WEBHOOK_SHARED_TOKEN",
    "STAFF_USERS_JSON",
    "STAFF_SESSION_SECRET",
    "STAFF_SESSION_TTL_MINUTES",
    "SITE_ACCESS_USERNAME",
    "SITE_ACCESS_PASSWORD",
    "CORS_ALLOWED_ORIGINS",
    "LLM_CALL_TIMEOUT_S",
    "SEED_INGEST_ON_START",
    "OUTBOX_CLAIM_BATCH",
    "OUTBOX_LEASE_S",
    "OUTBOX_PRUNE_INTERVAL_S",
    "OUTBOX_RETENTION_HOURS",
    "VISION_PROVIDER",
    "VISION_API_KEY",
    "VISION_MODEL",
    "VISION_BASE_URL",
    "VISION_MAX_IMAGE_BYTES",
    "ASR_PROVIDER",
    "ASR_API_KEY",
    "ASR_MODEL",
    "ASR_BASE_URL",
    "VOICE_MAX_AUDIO_BYTES",
    "MEDIA_MAX_ATTACHMENTS",
    "MEDIA_MAX_TOTAL_BYTES",
    "ALERT_ERROR_RATE_THRESHOLD",
    "ALERT_COST_PER_MESSAGE_USD",
    "ALERT_PENDING_APPROVAL_AGE_SECONDS",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "WORKER_ENABLED",
    "FAILURE_SEAM_ENABLED",
    "EVAL_BASE_URL",
    "EVAL_STAFF_USERNAME",
    "EVAL_STAFF_PASSWORD",
    "LOAD_BASE_URL",
    "LOAD_USERS",
    "LOAD_SPAWN_RATE",
    "LOAD_DURATION_SECONDS",
    "LOAD_MAX_ERROR_RATE",
    "LOAD_STAFF_USERNAME",
    "LOAD_STAFF_PASSWORD",
    "LOAD_SECOND_APPROVER_USERNAME",
    "LOAD_SECOND_APPROVER_PASSWORD",
)

BASE_ENVIRONMENT: dict[str, str] = {
    "DEFAULT_LLM_PROVIDER": "openrouter",
    "OPENROUTER_API_KEY": "unit-test-placeholder-key",
    "OPENROUTER_MODEL": "google/gemini-2.5-flash-lite",
    "GEMINI_API_KEY": "unit-test-placeholder-key",
    "GEMINI_MODEL": "gemini-3.1-flash-lite",
    "POSTGRES_USER": "rsa",
    "POSTGRES_PASSWORD": "unit-test-placeholder-password",
    "POSTGRES_HOST": "localhost",
    "POSTGRES_PORT": "5432",
    "POSTGRES_DB": "retail_support",
    "STAFF_SESSION_SECRET": "unit-test-placeholder-secret",
}


@pytest.fixture(autouse=True)
def clean_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    """Remove every settings key from the environment, then set the base set."""
    get_settings.cache_clear()
    for key in ENVIRONMENT_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in BASE_ENVIRONMENT.items():
        monkeypatch.setenv(key, value)
    yield
    get_settings.cache_clear()


@pytest.fixture()
def make_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Settings]:
    """Build a Settings instance isolated from the repository .env file."""

    def _make_settings(**overrides: str) -> Settings:
        get_settings.cache_clear()
        for key, value in overrides.items():
            if value == "":
                monkeypatch.delenv(key, raising=False)
            else:
                monkeypatch.setenv(key, value)
        return Settings(_env_file=None)

    return _make_settings


@pytest.fixture(autouse=True)
def isolate_from_repository_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run every unit test outside the repository so .env is never read."""
    monkeypatch.chdir(tmp_path)
