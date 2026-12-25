# t-v1-config: Configuration module (CFG-1)

Phase: Day 1 (complete)

## Source
- PRD: U-08, ED-24
- SPEC: Section 18 configuration reference

## Goal
One typed settings module that reads the environment once. Feature code never touches env vars. Every key in SPEC Section 18 exists with its default, and required keys fail fast with clear messages.

## Subtickets

- [x] src/config/settings.py with pydantic-settings, strict types, enums for provider and environment choices, extra fields forbidden. (src/config/settings.py, src/config/enums.py, ED-24)
- [x] Every SPEC Section 18 key present with its default, required keys marked required, plus the ED-41 and ED-43 extension keys (APP_REVISION, OTEL_EXPORTER_OTLP_HEADERS) and the derived fast and deep LLM timeouts. (tests/unit/test_config.py::TestDefaults, ::TestRequiredKeysFailFast, ::TestProviderSelectionAndTimeouts)
- [x] Parsed staff list model (STAFF_USERS_JSON) with argon2 hash fields (ED-25). (src/config/settings.py::StaffUserSpec, tests/unit/test_config.py::TestStaffUsersJson)
- [x] Pricing table model for LLM providers with verified_date (ED-07). (src/config/pricing.py, rates verified against the published provider pricing on 2026-12-25, tests/unit/test_config.py::TestPricing)
- [x] .env.example updated to match the final key set exactly, placeholders inert. (verified key for key by tests/unit/test_config.py::TestEnvExampleAlignment, OpenRouter fallback key placeholder added with ED-55, single .env convention noted with ED-56)
- [x] Tests: required-key failure messages, defaults, staff list parsing, pricing math. (tests/unit/test_config.py, 53 passed)

## Out of scope
- Reading the config into feature modules (each module's ticket).

## Edge cases
- STAFF_USERS_JSON malformed: fail at startup with a clear error, never at request time.
- Empty REDIS_URL in tests: cache layer disabled mode (EC-F-07 path).

## Verification
- [x] pytest tests/unit/test_config.py green. (53 passed, 2026-12-26)
- [x] Importing settings twice returns the same object (cached). (tests/unit/test_config.py::TestCachedSettings::test_get_settings_returns_the_same_object)

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] SPEC Section 18 and settings match key for key (tests/unit/test_config.py::TestEnvExampleAlignment::test_env_example_keys_match_settings_fields_exactly)
