"""Unit tests for the configuration module (CFG-1, SPEC Section 18).

Every test constructs Settings directly with the repository .env file
excluded, so the assertions cover exactly the field definitions, the
validators, and the pricing table, never the developer's real environment.
"""

from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.config.enums import Environment, LlmProvider, StaffRole
from src.config.pricing import (
    BUILTIN_LLM_PRICING,
    cost_usd,
    cost_usd_for_call,
    find_pricing,
    round_usd_cost,
)
from src.config.settings import (
    Settings,
    get_settings,
)

# ---------------------------------------------------------------------------
# Defaults: every SPEC Section 18 default, asserted key by key
# ---------------------------------------------------------------------------


class TestDefaults:
    def test_every_spec_section_18_default_applies(self) -> None:
        # OPENROUTER_*/GEMINI_* necessarily carry values (their validators
        # require them with the openrouter provider); their behavior is
        # covered by the required-key tests. Every remaining default here is
        # the SPEC Section 18 default.
        settings = Settings(_env_file=None)
        assert settings.environment is Environment.DEV
        assert settings.debug is False
        assert settings.openrouter_base_url == ""
        assert settings.openrouter_fallback_api_key.get_secret_value() == ""
        assert settings.gemini_transcribe_model == "gemini-transcribe-1"
        assert settings.openai_api_key.get_secret_value() == ""
        assert settings.anthropic_api_key.get_secret_value() == ""
        assert settings.embedding_provider is None
        assert settings.embedding_model == ""
        assert settings.redis_url == ""
        assert settings.db_pool_size == 20
        assert settings.db_max_overflow == 30
        assert settings.payments_base_url == "http://mock-payments:9000"
        assert settings.payments_timeout_connect_s == 2
        assert settings.payments_timeout_read_s == 8
        assert settings.refund_auto_limit_bdt == 2000
        assert settings.confirmation_ttl_seconds == 600
        assert settings.confirmation_affirmatives == ("yes", "y", "confirm")
        assert settings.reorder_window_seconds == 30
        assert settings.reply_latency_budget_s == 10
        assert settings.token_budget_per_message == 4000
        assert settings.webhook_text_max_chars == 4000
        assert settings.language_confidence_floor == 0.6
        assert settings.banglish_lexicon == ()
        assert settings.semantic_cache_threshold == 0.93
        assert settings.semantic_cache_ttl_hours == 24
        assert settings.semantic_cache_max_per_tenant == 1000
        assert settings.rate_limit_per_hour == 30
        assert settings.rate_limit_burst == 5
        assert settings.webhook_max_body_bytes == 65536
        assert settings.webhook_shared_token.get_secret_value() == ""
        assert settings.staff_session_ttl_minutes == 240
        assert settings.site_access_username == ""
        assert settings.site_access_password.get_secret_value() == ""
        assert settings.site_access_enabled is False
        assert settings.cors_allowed_origins == ()
        assert settings.llm_call_timeout_s == 12
        assert settings.seed_ingest_on_start is True
        assert settings.outbox_claim_batch == 10
        assert settings.outbox_lease_s == 60
        assert settings.outbox_prune_interval_s == 600
        assert settings.outbox_retention_hours == 24
        assert settings.vision_provider.value == "openrouter_gemini"
        assert settings.vision_api_key.get_secret_value() == ""
        assert settings.vision_model == "gpt-4o-mini"
        assert settings.vision_base_url == ""
        assert settings.vision_max_image_bytes == 2_000_000
        assert settings.asr_provider.value == "openrouter_gemini"
        assert settings.asr_api_key.get_secret_value() == ""
        assert settings.asr_model == "whisper-1"
        assert settings.asr_base_url == ""
        assert settings.voice_max_audio_bytes == 2_000_000
        assert settings.media_max_attachments == 2
        assert settings.media_max_total_bytes == 4_000_000
        assert settings.alert_error_rate_threshold == 0.05
        assert settings.alert_cost_per_message_usd == 0.005
        assert settings.alert_pending_approval_age_seconds == 3600
        assert settings.otel_exporter_otlp_endpoint == ""
        assert settings.otel_exporter_otlp_headers.get_secret_value() == ""
        assert settings.eval_base_url == "http://localhost:8000"
        assert settings.eval_staff_username == ""
        assert settings.eval_staff_password.get_secret_value() == ""
        assert settings.load_base_url == "http://localhost:8000"
        assert settings.load_users == 50
        assert settings.load_spawn_rate == 5.0
        assert settings.load_duration_seconds == 300
        assert settings.load_max_error_rate == 0.01
        assert settings.load_staff_username == ""
        assert settings.load_staff_password.get_secret_value() == ""
        assert settings.load_second_approver_username == ""
        assert settings.load_second_approver_password.get_secret_value() == ""

    def test_environment_values_parse_from_env(self, make_settings: object) -> None:
        del make_settings
        settings = Settings(_env_file=None, environment="staging")
        assert settings.environment is Environment.STAGING

    def test_env_ignore_empty_falls_back_to_defaults(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("REFUND_AUTO_LIMIT_BDT", "")
        monkeypatch.setenv("RATE_LIMIT_BURST", "")
        monkeypatch.setenv("SEED_INGEST_ON_START", "")
        monkeypatch.setenv("ENVIRONMENT", "")
        settings = Settings(_env_file=None)
        assert settings.refund_auto_limit_bdt == 2000
        assert settings.rate_limit_burst == 5
        assert settings.seed_ingest_on_start is True
        assert settings.environment is Environment.DEV


# ---------------------------------------------------------------------------
# Required keys fail fast with clear messages
# ---------------------------------------------------------------------------


class TestRequiredKeysFailFast:
    @pytest.mark.parametrize(
        ("key", "message_fragment"),
        [
            ("DEFAULT_LLM_PROVIDER", "default_llm_provider"),
            ("POSTGRES_USER", "postgres_user"),
            ("POSTGRES_PASSWORD", "postgres_password"),
            ("POSTGRES_HOST", "postgres_host"),
            ("POSTGRES_PORT", "postgres_port"),
            ("POSTGRES_DB", "postgres_db"),
            ("STAFF_SESSION_SECRET", "staff_session_secret"),
        ],
    )
    def test_missing_required_key_names_the_field(
        self,
        monkeypatch: pytest.MonkeyPatch,
        key: str,
        message_fragment: str,
    ) -> None:
        monkeypatch.delenv(key, raising=False)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert message_fragment in str(error_info.value)

    def test_empty_required_key_is_treated_as_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("STAFF_SESSION_SECRET", "")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "staff_session_secret" in str(error_info.value)


# ---------------------------------------------------------------------------
# Provider conditional requirements (SPEC 18: required for the chosen adapter)
# ---------------------------------------------------------------------------


class TestProviderRequirements:
    def test_openrouter_provider_needs_key_and_model(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "OPENROUTER_API_KEY" in str(error_info.value)

    def test_openrouter_provider_without_model_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "OPENROUTER_MODEL" in str(error_info.value)

    def test_openrouter_fallback_key_alone_satisfies_the_provider_requirement(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        monkeypatch.setenv("OPENROUTER_FALLBACK_API_KEY", "unit-test-fallback-key")
        settings = Settings(_env_file=None)
        assert settings.openrouter_api_key_values == ("unit-test-fallback-key",)

    def test_openrouter_keys_are_deduplicated_in_rotation_order(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENROUTER_API_KEY", "unit-test-primary-key")
        monkeypatch.setenv("OPENROUTER_FALLBACK_API_KEY", "unit-test-backup-key")
        settings = Settings(_env_file=None)
        assert settings.openrouter_api_key_values == (
            "unit-test-primary-key",
            "unit-test-backup-key",
        )
        duplicate = Settings(
            _env_file=None,
            openrouter_api_key="same-key",  # pragma: allowlist secret
            openrouter_fallback_api_key="same-key",  # pragma: allowlist secret
        )
        assert duplicate.openrouter_api_key_values == ("same-key",)

    def test_gemini_fallback_key_and_model_are_always_required(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "GEMINI_API_KEY" in str(error_info.value)

    def test_gemini_provider_without_model_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("GEMINI_MODEL", raising=False)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "GEMINI_MODEL" in str(error_info.value)

    def test_openai_provider_needs_its_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "openai")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "OPENAI_API_KEY" in str(error_info.value)

    def test_anthropic_provider_needs_its_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "anthropic")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "ANTHROPIC_API_KEY" in str(error_info.value)

    def test_pinned_model_must_be_in_the_pricing_table(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENROUTER_MODEL", "unknown/unpriced-model")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "pricing table" in str(error_info.value)


# ---------------------------------------------------------------------------
# Media provider readiness (ED-63)
# ---------------------------------------------------------------------------


class TestMediaProviderReadiness:
    def test_default_chain_is_ready_with_existing_provider_credentials(self) -> None:
        settings = Settings(_env_file=None)
        assert settings.is_vision_provider_ready is True
        assert settings.is_voice_provider_ready is True

    def test_default_chain_is_ready_with_fallback_openrouter_key(self) -> None:
        settings = Settings(
            _env_file=None,
            openrouter_api_key="",
            openrouter_fallback_api_key="unit-test-fallback-key",  # pragma: allowlist secret
        )
        assert settings.is_vision_provider_ready is True
        assert settings.is_voice_provider_ready is True

    def test_openai_compatible_override_needs_its_dedicated_or_shared_key(
        self,
    ) -> None:
        missing = Settings(
            _env_file=None,
            vision_provider="openai_compatible",
            vision_api_key="",
            openai_api_key="",
            asr_provider="openai_compatible",
            asr_api_key="",
        )
        assert missing.is_vision_provider_ready is False
        assert missing.is_voice_provider_ready is False

        dedicated = Settings(
            _env_file=None,
            vision_provider="openai_compatible",
            vision_api_key="unit-test-vision-key",  # pragma: allowlist secret
            asr_provider="openai_compatible",
            asr_api_key="unit-test-asr-key",  # pragma: allowlist secret
        )
        assert dedicated.is_vision_provider_ready is True
        assert dedicated.is_voice_provider_ready is True

        shared = Settings(
            _env_file=None,
            vision_provider="openai_compatible",
            vision_api_key="",
            openai_api_key="unit-test-openai-key",  # pragma: allowlist secret
            asr_provider="openai_compatible",
            asr_api_key="",
        )
        assert shared.is_vision_provider_ready is True
        assert shared.is_voice_provider_ready is True


# ---------------------------------------------------------------------------
# Staff identity list (ED-25): parse once, fail at startup, never at request
# ---------------------------------------------------------------------------


class TestStaffUsersJson:
    def test_valid_list_parses_into_typed_specs(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"amina","role":"approver","active":true,'
            '"password_hash":"$argon2id$v=19$m=65540,t=3,p=4'
            '$c29tZXNhbHQ$c2FsdGVkaGFzaA"}]',
        )
        settings = Settings(_env_file=None)
        staff_users = settings.staff_users
        assert len(staff_users) == 1
        assert staff_users[0].username == "amina"
        assert staff_users[0].role is StaffRole.APPROVER
        assert staff_users[0].active is True

    def test_default_empty_list_is_allowed_outside_production(self) -> None:
        settings = Settings(_env_file=None)
        assert settings.staff_users == ()

    def test_malformed_json_fails_at_startup_with_the_key_named(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("STAFF_USERS_JSON", "[{username: amina}]")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        message = str(error_info.value)
        assert "STAFF_USERS_JSON" in message
        assert "valid JSON" in message

    def test_non_list_json_fails_at_startup(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("STAFF_USERS_JSON", '{"username":"amina"}')
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "JSON array" in str(error_info.value)

    def test_unknown_fields_are_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"amina","role":"viewer","password":"plain"}]',
        )
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "STAFF_USERS_JSON" in str(error_info.value)

    def test_role_must_be_a_known_role(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"amina","role":"superadmin","active":true,'
            '"password_hash":"$argon2id$x"}]',
        )
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "role" in str(error_info.value)

    def test_password_hash_must_be_argon2id(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"amina","role":"viewer","active":true,'
            '"password_hash":"bcrypt-or-plain"}]',
        )
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "argon2id" in str(error_info.value)

    def test_duplicate_usernames_fail_at_startup(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        entry = (
            '{"username":"amina","role":"viewer","active":true,'
            '"password_hash":"$argon2id$x"}'
        )
        monkeypatch.setenv("STAFF_USERS_JSON", f"[{entry}, {entry}]")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "duplicate" in str(error_info.value).lower()

    def test_production_requires_a_non_empty_staff_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "STAFF_USERS_JSON" in str(error_info.value)


# ---------------------------------------------------------------------------
# Production hardening (SPEC 18 and SPEC 14)
# ---------------------------------------------------------------------------


class TestProductionHardening:
    def test_production_requires_redis(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"amina","role":"admin","active":true,'
            '"password_hash":"$argon2id$x"}]',
        )
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "REDIS_URL" in str(error_info.value)

    def test_production_forbids_debug(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("DEBUG", "true")
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"amina","role":"admin","active":true,'
            '"password_hash":"$argon2id$x"}]',
        )
        monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "DEBUG" in str(error_info.value)

    def test_empty_redis_url_is_allowed_in_dev(self) -> None:
        settings = Settings(_env_file=None)
        assert settings.redis_url == ""
        assert settings.db_pool_size == 20
        assert settings.db_max_overflow == 30

    def test_production_requires_site_access_gate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"tanvir_admin","role":"admin","active":true,'
            '"password_hash":"$argon2id$x"}]',
        )
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "SITE_ACCESS_USERNAME" in str(error_info.value)

    def test_production_accepts_configured_site_access_gate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"tanvir_admin","role":"admin","active":true,'
            '"password_hash":"$argon2id$x"}]',
        )
        monkeypatch.setenv("SITE_ACCESS_USERNAME", " site_access_user ")
        monkeypatch.setenv("SITE_ACCESS_PASSWORD", "a" * 64)
        monkeypatch.setenv(
            "CORS_ALLOWED_ORIGINS",
            "https://assignment.mushfiqurrahmanrobin.com",
        )
        settings = Settings(_env_file=None)
        assert settings.site_access_username == "site_access_user"
        assert settings.site_access_enabled is True
        assert settings.cors_allowed_origins == (
            "https://assignment.mushfiqurrahmanrobin.com",
        )

    def test_production_requires_explicit_cors_origins(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
        monkeypatch.setenv(
            "STAFF_USERS_JSON",
            '[{"username":"tanvir_admin","role":"admin","active":true,'
            '"password_hash":"$argon2id$x"}]',
        )
        monkeypatch.setenv("SITE_ACCESS_USERNAME", "site_access_user")
        monkeypatch.setenv("SITE_ACCESS_PASSWORD", "a" * 64)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "CORS_ALLOWED_ORIGINS" in str(error_info.value)


class TestSiteAccessGateSettings:
    def test_username_and_password_must_be_configured_together(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SITE_ACCESS_USERNAME", "site_access_user")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "SITE_ACCESS_USERNAME" in str(error_info.value)
        monkeypatch.setenv("SITE_ACCESS_USERNAME", "")
        monkeypatch.setenv("SITE_ACCESS_PASSWORD", "b" * 64)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "SITE_ACCESS_PASSWORD" in str(error_info.value)

    def test_password_must_meet_minimum_length(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SITE_ACCESS_USERNAME", "site_access_user")
        monkeypatch.setenv("SITE_ACCESS_PASSWORD", "too-short")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "SITE_ACCESS_PASSWORD" in str(error_info.value)

    def test_configured_gate_normalizes_username(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SITE_ACCESS_USERNAME", "  site_access_user  ")
        monkeypatch.setenv("SITE_ACCESS_PASSWORD", "c" * 64)
        settings = Settings(_env_file=None)
        assert settings.site_access_username == "site_access_user"
        assert settings.site_access_enabled is True


class TestCorsSettings:
    def test_comma_separated_origins_normalize_and_deduplicate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "CORS_ALLOWED_ORIGINS",
            " http://LOCALHOST:8000 , https://Assignment.MushfiqurRahmanRobin.com,"
            "http://localhost:8000 ",
        )
        settings = Settings(_env_file=None)
        assert settings.cors_allowed_origins == (
            "http://localhost:8000",
            "https://assignment.mushfiqurrahmanrobin.com",
        )

    def test_json_array_origins_are_accepted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "CORS_ALLOWED_ORIGINS",
            '["https://assignment.mushfiqurrahmanrobin.com"]',
        )
        settings = Settings(_env_file=None)
        assert settings.cors_allowed_origins == (
            "https://assignment.mushfiqurrahmanrobin.com",
        )

    @pytest.mark.parametrize(
        "origin",
        [
            "*",
            "https://*.mushfiqurrahmanrobin.com",
            "ftp://example.com",
            "https://user:pass@example.com",  # pragma: allowlist secret
            "https://example.com/path",
            "https://example.com?query=1",
            "https://example.com#fragment",
            "https://example.com:notaport",
        ],
    )
    def test_invalid_origins_fail_at_startup(
        self, monkeypatch: pytest.MonkeyPatch, origin: str
    ) -> None:
        monkeypatch.setenv("CORS_ALLOWED_ORIGINS", origin)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "CORS_ALLOWED_ORIGINS" in str(error_info.value)

    def test_malformed_json_and_non_string_entries_fail(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("CORS_ALLOWED_ORIGINS", '["https://example.com"')
        with pytest.raises(ValidationError):
            Settings(_env_file=None)
        monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "[123]")
        with pytest.raises(ValidationError):
            Settings(_env_file=None)


# ---------------------------------------------------------------------------
# Pricing table and cost math (ED-07, ED-23, SPEC Section 8)
# ---------------------------------------------------------------------------


class TestPricing:
    def test_builtin_table_carries_the_verified_pin_date(self) -> None:
        models = {(entry.provider, entry.model) for entry in BUILTIN_LLM_PRICING}
        assert (LlmProvider.OPENROUTER, "google/gemini-2.5-flash-lite") in models
        assert (LlmProvider.GEMINI, "gemini-3.1-flash-lite") in models
        assert (LlmProvider.GEMINI, "gemini-transcribe-1") in models
        assert (LlmProvider.GEMINI, "gemini-embedding-001") in models
        for entry in BUILTIN_LLM_PRICING:
            assert entry.verified_date.isoformat() in {"2026-12-25", "2026-12-26"}

    def test_find_pricing_returns_the_matching_row(self) -> None:
        openrouter_row = find_pricing(
            LlmProvider.OPENROUTER, "google/gemini-2.5-flash-lite"
        )
        assert openrouter_row is not None
        assert openrouter_row.input_usd_per_million_tokens == Decimal("0.10")
        assert openrouter_row.cached_input_usd_per_million_tokens == Decimal("0.01")
        assert openrouter_row.output_usd_per_million_tokens == Decimal("0.40")
        assert openrouter_row.audio_input_usd_per_million_tokens == Decimal("0.30")
        assert openrouter_row.verified_date.isoformat() == "2026-12-26"
        gemini_row = find_pricing(LlmProvider.GEMINI, "gemini-3.1-flash-lite")
        assert gemini_row is not None
        assert gemini_row.input_usd_per_million_tokens == Decimal("0.25")
        assert gemini_row.cached_input_usd_per_million_tokens == Decimal("0.025")
        assert gemini_row.output_usd_per_million_tokens == Decimal("1.50")
        assert gemini_row.verified_date.isoformat() == "2026-12-25"
        transcribe_row = find_pricing(LlmProvider.GEMINI, "gemini-transcribe-1")
        assert transcribe_row is not None
        assert transcribe_row.input_usd_per_million_tokens == Decimal("1.25")
        assert transcribe_row.cached_input_usd_per_million_tokens == Decimal("0")
        assert transcribe_row.output_usd_per_million_tokens == Decimal("7.50")
        assert transcribe_row.audio_input_usd_per_million_tokens == Decimal("1.25")
        assert transcribe_row.verified_date.isoformat() == "2026-12-26"

    def test_find_pricing_returns_none_for_unknown_model(self) -> None:
        assert find_pricing(LlmProvider.OPENAI, "gpt-unknown") is None

    def test_cost_math_follows_the_spec_formula(self) -> None:
        row = find_pricing(LlmProvider.OPENROUTER, "google/gemini-2.5-flash-lite")
        assert row is not None
        cost = cost_usd(
            row, prompt_tokens=1000, cached_tokens=600, completion_tokens=200
        )
        expected = (
            Decimal(400) * Decimal("0.10")
            + Decimal(600) * Decimal("0.01")
            + Decimal(200) * Decimal("0.40")
        ) / Decimal(1_000_000)
        assert cost == expected
        assert cost == Decimal("0.000126")

    def test_cost_math_is_zero_when_nothing_is_spent(self) -> None:
        row = find_pricing(LlmProvider.GEMINI, "gemini-3.1-flash-lite")
        assert row is not None
        assert cost_usd(row, 0, 0, 0) == Decimal("0")

    def test_audio_input_rate_applies_to_speech_media_calls(self) -> None:
        row = find_pricing(LlmProvider.OPENROUTER, "google/gemini-2.5-flash-lite")
        assert row is not None
        cost = cost_usd(
            row,
            prompt_tokens=1000,
            cached_tokens=600,
            completion_tokens=200,
            audio_input=True,
        )
        expected = (
            Decimal(400) * Decimal("0.30")
            + Decimal(600) * Decimal("0.01")
            + Decimal(200) * Decimal("0.40")
        ) / Decimal(1_000_000)
        assert cost == expected

    def test_gemini_transcribe_1_cost_matches_verified_rates(self) -> None:
        cost = cost_usd_for_call(
            LlmProvider.GEMINI,
            "gemini-transcribe-1",
            prompt_tokens=71,
            cached_tokens=0,
            completion_tokens=11,
        )
        assert round_usd_cost(cost) == Decimal("0.000171")

    def test_cached_tokens_may_not_exceed_prompt_tokens(self) -> None:
        row = find_pricing(LlmProvider.OPENROUTER, "google/gemini-2.5-flash-lite")
        assert row is not None
        with pytest.raises(ValueError, match="cached tokens"):
            cost_usd(row, 10, 11, 5)

    def test_cost_usd_for_call_uses_the_table(self) -> None:
        cost = cost_usd_for_call(
            LlmProvider.GEMINI,
            "gemini-embedding-001",
            prompt_tokens=2_000_000,
            cached_tokens=0,
            completion_tokens=0,
        )
        assert cost == Decimal("0.30")

    def test_cost_usd_for_call_raises_a_typed_error_for_unknown_models(self) -> None:
        with pytest.raises(LookupError):
            cost_usd_for_call(LlmProvider.OPENAI, "gpt-unknown", 10, 0, 5)

    def test_round_usd_cost_quantizes_to_the_record_boundary(self) -> None:
        raw = Decimal("0.000126123456789")
        assert round_usd_cost(raw) == Decimal("0.000126")
        assert round_usd_cost(Decimal("0.0001265")) == Decimal("0.000127")


# ---------------------------------------------------------------------------
# Resolved values: override or documented default
# ---------------------------------------------------------------------------


class TestResolvedProperties:
    def test_openrouter_base_url_override_is_respected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.example/api/v1")
        settings = Settings(_env_file=None)
        assert (
            settings.resolved_openrouter_base_url == "https://openrouter.example/api/v1"
        )

    def test_openrouter_base_url_default_applies_when_unset(self) -> None:
        settings = Settings(_env_file=None)
        assert settings.resolved_openrouter_base_url == "https://openrouter.ai/api/v1"

    def test_banglish_lexicon_override_is_respected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("BANGLISH_LEXICON", '["kotha", "lagche"]')
        settings = Settings(_env_file=None)
        assert settings.effective_banglish_lexicon == ("kotha", "lagche")

    def test_banglish_lexicon_builtin_applies_when_unset(self) -> None:
        settings = Settings(_env_file=None)
        assert "kothay" in settings.effective_banglish_lexicon
        assert len(settings.effective_banglish_lexicon) > 10


# ---------------------------------------------------------------------------
# Cached settings access (t-v1-config verification item)
# ---------------------------------------------------------------------------


class TestCachedSettings:
    def test_get_settings_returns_the_same_object(self) -> None:
        get_settings.cache_clear()
        first = get_settings()
        second = get_settings()
        assert first is second

    def test_environment_changes_take_effect_after_cache_clear(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.chdir(tmp_path)
        get_settings.cache_clear()
        settings_before = get_settings()
        monkeypatch.setenv("ENVIRONMENT", "staging")
        get_settings.cache_clear()
        settings_after = get_settings()
        assert settings_before is not settings_after
        assert settings_after.environment is Environment.STAGING


# ---------------------------------------------------------------------------
# The .env.example template must carry exactly the settings key set
# ---------------------------------------------------------------------------


class TestEnvExampleAlignment:
    def test_env_example_keys_match_settings_fields_exactly(self) -> None:
        repository_root = Path(__file__).resolve().parents[2]
        env_example = repository_root / ".env.example"
        documented_keys = {
            line.split("=", 1)[0].strip()
            for line in env_example.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#") and "=" in line
        }
        field_keys = {field_name.upper() for field_name in Settings.model_fields}
        assert field_keys == documented_keys


# ---------------------------------------------------------------------------
# Provider selection and derived timeouts (M2, M3)
# ---------------------------------------------------------------------------


class TestProviderSelectionAndTimeouts:
    def test_unimplemented_provider_with_key_fails_clear(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "openai")
        monkeypatch.setenv("OPENAI_API_KEY", "unit-test-openai-key")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "no adapter in v1" in str(error_info.value)

    def test_gemini_default_requires_openrouter_fallback_pair(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "gemini")
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "OPENROUTER_API_KEY" in str(error_info.value)

    def test_unimplemented_embedding_provider_fails_at_startup(self) -> None:
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None, embedding_provider="openai")
        assert "EMBEDDING_PROVIDER" in str(error_info.value)

    def test_unpriced_embedding_model_fails_at_startup(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("EMBEDDING_MODEL", "unknown/embedding-model")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "EMBEDDING_MODEL" in str(error_info.value)

    def test_unpriced_gemini_transcribe_model_fails_at_startup(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("GEMINI_TRANSCRIBE_MODEL", "gemini-unknown-transcribe")
        with pytest.raises(ValidationError) as error_info:
            Settings(_env_file=None)
        assert "gemini-unknown-transcribe" in str(error_info.value)
        assert "pricing table" in str(error_info.value)

    def test_agent_timeouts_derive_from_the_llm_timeout_base(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        settings = Settings(_env_file=None)
        assert settings.fast_llm_timeout_s == 5.0
        assert settings.deep_llm_timeout_s == 12.0
        monkeypatch.setenv("LLM_CALL_TIMEOUT_S", "20")
        slower = Settings(_env_file=None)
        assert slower.fast_llm_timeout_s == 5.0
        assert slower.deep_llm_timeout_s == 20.0
        monkeypatch.setenv("LLM_CALL_TIMEOUT_S", "3")
        faster = Settings(_env_file=None)
        assert faster.fast_llm_timeout_s == 3.0
        assert faster.deep_llm_timeout_s == 3.0
