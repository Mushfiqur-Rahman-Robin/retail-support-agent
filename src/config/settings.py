"""Typed application settings, the single environment reader (ED-24).

Feature code never touches environment variables: everything arrives parsed,
validated and typed through :class:`Settings`, constructed exactly once and
cached by :func:`get_settings`. Every key of SPEC Section 18 exists here with
its default, required keys fail fast with a message that names the key, and
empty environment values fall back to defaults so the inert placeholders in
``.env.example`` can never activate a half configured integration.

Secrets are ``SecretStr`` so an accidental repr, log line or error message
masks them; the raw value is extracted only where it is strictly needed
(config-management skill). Bounded choices are enums (type-safety skill) and
extra fields are forbidden, so an unknown environment key or a stray field
fails loudly instead of silently changing behavior.
"""

import json
from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit

import pydantic
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SecretStr,
    TypeAdapter,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from src.config.enums import Environment, LlmProvider, MediaProvider, StaffRole
from src.config.pricing import find_pricing

DEFAULT_ENV_FILE: str = ".env"
"""Repository .env file read once by the settings source (ED-24)."""

DEFAULT_OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
"""OpenRouter endpoint used when OPENROUTER_BASE_URL is not configured."""

DEFAULT_OPENAI_BASE_URL: str = "https://api.openai.com/v1"
"""OpenAI compatible endpoint for optional media provider overrides (ED-52, ED-53, ED-63)."""

DEFAULT_AFFIRMATIVE_TOKENS: tuple[str, ...] = ("yes", "y", "confirm")
"""Deterministic confirmation tokens (ED-26), the SPEC Section 18 default."""

MIN_SITE_ACCESS_PASSWORD_CHARS: int = 32
"""Minimum shared interface password length (ED-61), 64 hex chars recommended."""

FAST_LLM_TIMEOUT_CAP_S: int = 5
"""The fast screen cap: language and guardrail agents use 5s (SPEC 8)."""

BUILTIN_BANGLISH_LEXICON: tuple[str, ...] = (
    "ami",
    "amar",
    "apnar",
    "kemon",
    "achen",
    "kothay",
    "kivabe",
    "koto",
    "lagbe",
    "chai",
    "chahi",
    "dorkar",
    "hobe",
    "hochhe",
    "korchhi",
    "keno",
    "khub",
    "bhalo",
    "emon",
    "ache",
    "chilo",
    "hoyeche",
    "kichu",
    "ekhane",
    "dao",
    "den",
    "kore",
    "erkmn",
)
"""Romanized Bengali markers for register detection (SPEC 10 tier two)."""


def _normalize_cors_origin(origin: str) -> str:
    """Validate one explicit HTTP origin and return its canonical form."""
    if "*" in origin:
        raise ValueError("CORS_ALLOWED_ORIGINS must not contain wildcards")
    parts = urlsplit(origin)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        raise ValueError(
            "CORS_ALLOWED_ORIGINS entries must be explicit http or https origins"
        )
    if parts.username is not None or parts.password is not None:
        raise ValueError("CORS_ALLOWED_ORIGINS entries must not include credentials")
    if parts.path or parts.query or parts.fragment:
        raise ValueError(
            "CORS_ALLOWED_ORIGINS entries must not include a path, query or fragment"
        )
    try:
        hostname = parts.hostname
        port = parts.port
    except ValueError as error:
        raise ValueError(
            "CORS_ALLOWED_ORIGINS entries must have a valid host and port"
        ) from error
    if not hostname:
        raise ValueError("CORS_ALLOWED_ORIGINS entries must have a host")
    normalized_host = hostname.lower()
    if ":" in normalized_host:
        normalized_host = f"[{normalized_host}]"
    normalized = f"{parts.scheme.lower()}://{normalized_host}"
    if port is not None:
        normalized = f"{normalized}:{port}"
    return normalized


class StaffUserSpec(BaseModel):
    """One provisioned staff identity (ED-25, FR-26).

    Passwords never travel as plaintext: the owner provisions argon2id hashes
    via STAFF_USERS_JSON (the runbook documents the hash command), and the
    strict argon2id prefix check fails misconfigured identities at startup
    instead of at the first login attempt.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    username: str = Field(min_length=1)
    role: StaffRole
    active: bool = True
    password_hash: SecretStr
    tenant_code: str | None = Field(default=None, min_length=1)

    @field_validator("tenant_code")
    @classmethod
    def normalize_tenant_code(cls, value: str | None) -> str | None:
        """Normalize an optional brand scope for staff isolation (FR-04)."""
        if value is None:
            return None
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("tenant_code must not be blank")
        return normalized

    @field_validator("password_hash")
    @classmethod
    def validate_password_hash_is_argon2id(cls, value: SecretStr) -> SecretStr:
        """Reject any hash format other than argon2id at the boundary."""
        if not value.get_secret_value().startswith("$argon2id$"):
            raise ValueError("password_hash must be an argon2id hash (ED-25)")
        return value


class Settings(BaseSettings):
    """The full typed configuration surface of SPEC Section 18."""

    model_config = SettingsConfigDict(
        env_file=DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="forbid",
    )

    _staff_users: tuple[StaffUserSpec, ...] = PrivateAttr(())

    # --- Application -------------------------------------------------------
    environment: Environment = Environment.DEV
    debug: bool = False
    app_revision: str = "dev"

    # --- LLM layer (model agnostic per U-01, ED-07) -------------------------
    default_llm_provider: LlmProvider
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_fallback_api_key: SecretStr = SecretStr("")
    openrouter_model: str = ""
    openrouter_base_url: str = ""
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = ""
    gemini_transcribe_model: str = "gemini-transcribe-1"
    openai_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    embedding_provider: LlmProvider | None = None
    embedding_model: str = ""

    # --- Datastores (ED-19, ED-20) ------------------------------------------
    postgres_user: str
    postgres_password: SecretStr
    postgres_host: str
    postgres_port: int = Field(ge=1, le=65535)
    postgres_db: str
    redis_url: str = ""
    db_pool_size: int = Field(default=20, ge=1)
    db_max_overflow: int = Field(default=30, ge=0)

    # --- Payment provider mock (SPEC 12.2) ----------------------------------
    payments_base_url: str = "http://mock-payments:9000"
    payments_timeout_connect_s: int = Field(default=2, ge=1)
    payments_timeout_read_s: int = Field(default=8, ge=1)

    # --- Money and conversation behavior (ED-11, ED-26, FR-03, FR-18) -------
    refund_auto_limit_bdt: int = Field(default=2000, ge=0)
    confirmation_ttl_seconds: int = Field(default=600, ge=1)
    confirmation_affirmatives: tuple[str, ...] = DEFAULT_AFFIRMATIVE_TOKENS
    reorder_window_seconds: int = Field(default=30, ge=0)
    reply_latency_budget_s: int = Field(default=10, ge=1)

    # --- Cost and intake guards (FR-25, FR-01, EC-M-15, EC-M-16) ------------
    token_budget_per_message: int = Field(default=4000, ge=1)
    webhook_text_max_chars: int = Field(default=4000, ge=1)
    webhook_max_body_bytes: int = Field(default=65536, ge=1)
    webhook_shared_token: SecretStr = SecretStr("")

    # --- Language detection (SPEC 10, ED-08) --------------------------------
    language_confidence_floor: float = Field(default=0.6, ge=0, le=1)
    banglish_lexicon: tuple[str, ...] = ()

    # --- Semantic cache (ED-32) ---------------------------------------------
    semantic_cache_threshold: float = Field(default=0.93, ge=0, le=1)
    semantic_cache_ttl_hours: int = Field(default=24, ge=1)
    semantic_cache_max_per_tenant: int = Field(default=1000, ge=1)

    # --- Rate limiting (ED-33) ----------------------------------------------
    rate_limit_per_hour: int = Field(default=30, ge=1)
    rate_limit_burst: int = Field(default=5, ge=1)

    # --- LLM timeouts (SPEC 8) ----------------------------------------------
    llm_call_timeout_s: int = Field(default=12, ge=1)

    # --- Ingestion and outbox (FR-05, ED-34) --------------------------------
    seed_ingest_on_start: bool = True
    worker_enabled: bool = True
    failure_seam_enabled: bool = False
    outbox_claim_batch: int = Field(default=10, ge=1)
    outbox_lease_s: int = Field(default=60, ge=1)
    outbox_prune_interval_s: int = Field(default=600, ge=1)
    outbox_retention_hours: int = Field(default=24, ge=1)

    # --- Staff auth (FR-26, ED-25) ------------------------------------------
    staff_users_json: str = "[]"
    staff_session_secret: SecretStr
    staff_session_ttl_minutes: int = Field(default=240, ge=1)

    # --- Production interface access gate (ED-61) ---------------------------
    site_access_username: str = ""
    site_access_password: SecretStr = SecretStr("")

    # --- Browser CORS policy (ED-68) ----------------------------------------
    cors_allowed_origins: Annotated[tuple[str, ...], NoDecode] = ()

    # --- Bonus media adapters (ED-52, ED-53, ED-63) -------------------------
    vision_provider: MediaProvider = MediaProvider.OPENROUTER_GEMINI
    vision_api_key: SecretStr = SecretStr("")
    vision_model: str = "gpt-4o-mini"
    vision_base_url: str = ""
    vision_max_image_bytes: int = Field(default=2_000_000, ge=1)
    asr_provider: MediaProvider = MediaProvider.OPENROUTER_GEMINI
    asr_api_key: SecretStr = SecretStr("")
    asr_model: str = "whisper-1"
    asr_base_url: str = ""
    voice_max_audio_bytes: int = Field(default=2_000_000, ge=1)
    media_max_attachments: int = Field(default=2, ge=1, le=2)
    media_max_total_bytes: int = Field(default=4_000_000, ge=1)

    # --- Bonus analytics alerts (ED-51) -------------------------------------
    alert_error_rate_threshold: float = Field(default=0.05, ge=0, le=1)
    alert_cost_per_message_usd: float = Field(default=0.005, ge=0)
    alert_pending_approval_age_seconds: int = Field(default=3600, ge=1)

    # --- Observability (ED-36) ----------------------------------------------
    otel_exporter_otlp_endpoint: str = ""
    otel_exporter_otlp_headers: SecretStr = SecretStr("")

    # --- Evaluation and load harness (Day 3) --------------------------------
    eval_base_url: str = "http://localhost:8000"
    eval_staff_username: str = ""
    eval_staff_password: SecretStr = SecretStr("")
    load_base_url: str = "http://localhost:8000"
    load_users: int = Field(default=50, ge=1)
    load_spawn_rate: float = Field(default=5.0, gt=0)
    load_duration_seconds: int = Field(default=300, ge=1)
    load_max_error_rate: float = Field(default=0.01, ge=0, le=1)
    load_staff_username: str = ""
    load_staff_password: SecretStr = SecretStr("")
    load_second_approver_username: str = ""
    load_second_approver_password: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def validate_otel_headers_shape(self) -> "Settings":
        """Reject malformed OTLP header lists at startup (SPEC 15.5)."""
        raw = self.otel_exporter_otlp_headers.get_secret_value().strip()
        if not raw:
            return self
        for entry in raw.split(","):
            stripped = entry.strip()
            if not stripped:
                continue
            if "=" not in stripped:
                raise ValueError(
                    "OTEL_EXPORTER_OTLP_HEADERS must use comma separated "
                    "key=value entries"
                )
            name, _value = stripped.split("=", 1)
            if not name.strip():
                raise ValueError(
                    "OTEL_EXPORTER_OTLP_HEADERS entries need a non empty header name"
                )
        return self

    @field_validator(
        "confirmation_affirmatives",
        "banglish_lexicon",
    )
    @classmethod
    def validate_tokens_are_non_empty(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Reject empty list entries: exact matching needs real tokens."""
        if any(not token for token in value):
            raise ValueError("configured token lists must not contain empty strings")
        return value

    @field_validator("site_access_username")
    @classmethod
    def normalize_site_access_username(cls, value: str) -> str:
        """Trim surrounding whitespace from the shared interface username."""
        return value.strip()

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def parse_cors_allowed_origins(cls, value: object) -> tuple[str, ...]:
        """Parse a comma separated list or JSON array of exact origins."""
        if value is None:
            return ()
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return ()
            if raw.startswith("["):
                try:
                    decoded = json.loads(raw)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        "CORS_ALLOWED_ORIGINS must be a comma separated list "
                        "or JSON array of origins"
                    ) from error
                try:
                    items = TypeAdapter(list[str]).validate_python(decoded)
                except pydantic.ValidationError as error:
                    raise ValueError(
                        "CORS_ALLOWED_ORIGINS JSON value must be a list of origins"
                    ) from error
            else:
                items = raw.split(",")
        elif isinstance(value, (list, tuple)):
            try:
                items = TypeAdapter(list[str]).validate_python(value)
            except pydantic.ValidationError as error:
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS entries must be strings"
                ) from error
        else:
            raise ValueError(
                "CORS_ALLOWED_ORIGINS must be a comma separated list "
                "or JSON array of origins"
            )
        normalized: list[str] = []
        for item in items:
            stripped = item.strip()
            if not stripped:
                continue
            origin = _normalize_cors_origin(stripped)
            if origin not in normalized:
                normalized.append(origin)
        return tuple(normalized)

    @model_validator(mode="after")
    def validate_site_access_pair(self) -> "Settings":
        """Require both shared interface gate keys together (ED-61)."""
        password = self.site_access_password.get_secret_value()
        has_username = bool(self.site_access_username)
        has_password = bool(password)
        if has_username != has_password:
            raise ValueError(
                "SITE_ACCESS_USERNAME and SITE_ACCESS_PASSWORD must be set together"
            )
        if has_password and len(password) < MIN_SITE_ACCESS_PASSWORD_CHARS:
            raise ValueError(
                "SITE_ACCESS_PASSWORD must be at least "
                f"{MIN_SITE_ACCESS_PASSWORD_CHARS} characters"
            )
        return self

    @model_validator(mode="after")
    def parse_staff_users(self) -> "Settings":
        """Parse STAFF_USERS_JSON once, with a message that names the key.

        Malformed configuration must fail at startup with a clear error,
        never at request time (t-v1-config edge case).
        """
        raw = self.staff_users_json
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError(
                "STAFF_USERS_JSON is not valid JSON: "
                f"{error.msg} at position {error.pos}"
            ) from error
        if not isinstance(parsed, list):
            raise ValueError(
                f"STAFF_USERS_JSON must be a JSON array of staff objects, "
                f"got {type(parsed).__name__}"
            )
        try:
            staff_users = tuple(
                TypeAdapter(list[StaffUserSpec]).validate_python(parsed)
            )
        except pydantic.ValidationError as error:
            raise ValueError(
                f"STAFF_USERS_JSON contains an invalid staff entry: {error}"
            ) from error
        usernames = [spec.username for spec in staff_users]
        if len(set(usernames)) != len(usernames):
            duplicates = sorted(
                {name for name in usernames if usernames.count(name) > 1}
            )
            raise ValueError(
                f"STAFF_USERS_JSON contains duplicate usernames: {duplicates}"
            )
        self._staff_users = staff_users
        return self

    @model_validator(mode="after")
    def validate_provider_requirements(self) -> "Settings":
        """Require the credentials and model ids of the configured adapters.

        The primary adapter needs its key and its pinned model id; the Gemini
        fallback must always be runnable (FR-18); an optional adapter that is
        selected must have its key (SPEC Section 18).
        """
        if self.default_llm_provider in {
            LlmProvider.OPENROUTER,
            LlmProvider.GEMINI,
        }:
            if not self.openrouter_api_key_values:
                raise ValueError(
                    "OPENROUTER_API_KEY (or OPENROUTER_FALLBACK_API_KEY) is "
                    "required for the OpenRouter primary/fallback pair (ED-07, ED-55)"
                )
            if not self.openrouter_model:
                raise ValueError(
                    "OPENROUTER_MODEL is required for the OpenRouter "
                    "primary/fallback pair (ED-07 pins the model id in config)"
                )
        if not self.gemini_api_key.get_secret_value():
            raise ValueError(
                "GEMINI_API_KEY is required: the Gemini direct adapter is the "
                "fallback of FR-18 and must always be configurable"
            )
        if not self.gemini_model:
            raise ValueError("GEMINI_MODEL is required for the Gemini fallback adapter")
        if not self.gemini_transcribe_model:
            raise ValueError(
                "GEMINI_TRANSCRIBE_MODEL is required for the Gemini voice fallback"
            )
        if self.default_llm_provider is LlmProvider.OPENAI and not (
            self.openai_api_key.get_secret_value()
        ):
            raise ValueError(
                "OPENAI_API_KEY is required when the default provider is openai"
            )
        if self.default_llm_provider is LlmProvider.ANTHROPIC and not (
            self.anthropic_api_key.get_secret_value()
        ):
            raise ValueError(
                "ANTHROPIC_API_KEY is required when the default provider is anthropic"
            )
        if self.default_llm_provider in {LlmProvider.OPENAI, LlmProvider.ANTHROPIC}:
            raise ValueError(
                f"DEFAULT_LLM_PROVIDER {self.default_llm_provider.value!r} has no "
                "adapter in v1: the implemented pair is OpenRouter primary and "
                "Gemini direct fallback (ED-07)"
            )
        for provider, model in (
            (LlmProvider.OPENROUTER, self.openrouter_model),
            (LlmProvider.GEMINI, self.gemini_model),
            (LlmProvider.GEMINI, self.gemini_transcribe_model),
        ):
            if model and find_pricing(provider, model) is None:
                raise ValueError(
                    f"model {model!r} for provider {provider.value} is not in "
                    "the pricing table (src/config/pricing.py): cost accounting "
                    "would silently report zero (FR-25)"
                )
        if (
            self.embedding_provider is not None
            and self.embedding_provider is not LlmProvider.GEMINI
        ):
            raise ValueError(
                "EMBEDDING_PROVIDER "
                f"{self.embedding_provider.value!r} has no embeddings adapter "
                "in v1: Gemini is the configured embeddings provider (ED-07)"
            )
        if (
            self.embedding_model
            and find_pricing(LlmProvider.GEMINI, self.embedding_model) is None
        ):
            raise ValueError(
                f"EMBEDDING_MODEL {self.embedding_model!r} is not in the "
                "pricing table (src/config/pricing.py): cost accounting would "
                "silently report zero (FR-25)"
            )
        return self

    @model_validator(mode="after")
    def validate_production_hardening(self) -> "Settings":
        """Enforce the production invariants of SPEC Sections 14 and 18."""
        if self.environment is not Environment.PRODUCTION:
            return self
        if not self.redis_url:
            raise ValueError(
                "REDIS_URL is required in production (semantic cache, dedup "
                "marker and rate limits all run on Redis)"
            )
        if not self._staff_users:
            raise ValueError(
                "STAFF_USERS_JSON must list at least one active staff identity "
                "in production (FR-26)"
            )
        if self.debug:
            raise ValueError(
                "DEBUG must not be enabled in production (SPEC Section 18)"
            )
        if not self.site_access_enabled:
            raise ValueError(
                "SITE_ACCESS_USERNAME and SITE_ACCESS_PASSWORD are required in "
                "production to protect the interface (ED-61)"
            )
        if not self.cors_allowed_origins:
            raise ValueError(
                "CORS_ALLOWED_ORIGINS must list at least one explicit origin in "
                "production (ED-68)"
            )
        return self

    @property
    def site_access_enabled(self) -> bool:
        """Whether the production interface access gate is configured."""
        return bool(self.site_access_username) and bool(
            self.site_access_password.get_secret_value()
        )

    @property
    def staff_users(self) -> tuple[StaffUserSpec, ...]:
        """The parsed staff identities, typed and startup validated (ED-25)."""
        return self._staff_users

    @property
    def openrouter_api_key_values(self) -> tuple[str, ...]:
        """Return the configured OpenRouter keys in fallback rotation order.

        The primary key is tried first. When it is empty or rejected for an
        authentication or quota reason the optional fallback credential from
        OPENROUTER_FALLBACK_API_KEY is used without changing the provider or
        model identity (ED-55).
        """
        keys: list[str] = []
        for secret in (self.openrouter_api_key, self.openrouter_fallback_api_key):
            value = secret.get_secret_value()
            if value and value not in keys:
                keys.append(value)
        return tuple(keys)

    @property
    def resolved_openrouter_base_url(self) -> str:
        """The configured OpenRouter endpoint or the documented default."""
        if self.openrouter_base_url:
            return self.openrouter_base_url
        return DEFAULT_OPENROUTER_BASE_URL

    @property
    def resolved_vision_base_url(self) -> str:
        """The configured vision endpoint or the documented default."""
        return (self.vision_base_url or DEFAULT_OPENAI_BASE_URL).rstrip("/")

    @property
    def resolved_asr_base_url(self) -> str:
        """The configured speech endpoint or the documented default."""
        return (self.asr_base_url or DEFAULT_OPENAI_BASE_URL).rstrip("/")

    @property
    def effective_vision_api_key(self) -> str:
        """Return the dedicated vision key or the shared OpenAI key."""
        return (
            self.vision_api_key.get_secret_value()
            or self.openai_api_key.get_secret_value()
        )

    @property
    def effective_asr_api_key(self) -> str:
        """Return the dedicated ASR key or the shared OpenAI key."""
        return (
            self.asr_api_key.get_secret_value()
            or self.openai_api_key.get_secret_value()
        )

    @property
    def is_vision_provider_ready(self) -> bool:
        """Whether the configured vision provider has usable credentials.

        The default OpenRouter primary and Gemini fallback chain is usable
        when either provider credential exists. A dedicated OpenAI compatible
        adapter override needs its own key or the shared OpenAI key (ED-63).
        """
        if self.vision_provider is MediaProvider.OPENAI_COMPATIBLE:
            return bool(self.effective_vision_api_key)
        return bool(self.openrouter_api_key_values) or bool(
            self.gemini_api_key.get_secret_value()
        )

    @property
    def is_voice_provider_ready(self) -> bool:
        """Whether the configured speech provider has usable credentials."""
        if self.asr_provider is MediaProvider.OPENAI_COMPATIBLE:
            return bool(self.effective_asr_api_key)
        return bool(self.openrouter_api_key_values) or bool(
            self.gemini_api_key.get_secret_value()
        )

    @property
    def effective_banglish_lexicon(self) -> tuple[str, ...]:
        """The configured lexicon or the built-in romanized Bengali markers."""
        if self.banglish_lexicon:
            return self.banglish_lexicon
        return BUILTIN_BANGLISH_LEXICON

    @property
    def fast_llm_timeout_s(self) -> float:
        """Fast screen timeout derived from LLM_CALL_TIMEOUT_S (SPEC 8)."""
        return float(min(FAST_LLM_TIMEOUT_CAP_S, self.llm_call_timeout_s))

    @property
    def deep_llm_timeout_s(self) -> float:
        """Deep agent timeout: the configured LLM_CALL_TIMEOUT_S base."""
        return float(self.llm_call_timeout_s)

    @property
    def effective_embedding_model(self) -> str:
        """The configured embedding model or the pinned built-in default."""
        return self.embedding_model or "gemini-embedding-001"

    @property
    def staff_users_by_username(self) -> dict[str, StaffUserSpec]:
        """The parsed staff identities keyed by username for login lookup."""
        return {user.username: user for user in self._staff_users}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Build the process wide Settings exactly once and cache it.

    The cache guarantees importing settings repeatedly returns the same
    object (t-v1-config verification item). Tests call
    ``get_settings.cache_clear()`` to observe environment changes.
    """
    # pyright has no pydantic-settings plugin: it cannot see that the
    # constructor's required fields are supplied from environment sources at
    # runtime. The runtime guarantee is covered by the unit tests, which is
    # exactly the boundary those tests own.
    return Settings()  # pyright: ignore[reportCallIssue]
