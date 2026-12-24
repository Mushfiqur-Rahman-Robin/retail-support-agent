# t-v1-config: Configuration module (CFG-1)

Phase: Day 1 (pending)

## Source
- PRD: U-08, ED-24
- SPEC: Section 18 configuration reference

## Goal
One typed settings module that reads the environment once. Feature code never touches env vars. Every key in SPEC Section 18 exists with its default, and required keys fail fast with clear messages.

## Subtickets

- [ ] src/config/settings.py with pydantic-settings, strict types, enums for provider and environment choices, extra fields forbidden.
- [ ] Every SPEC Section 18 key present with its default, required keys marked required.
- [ ] Parsed staff list model (STAFF_USERS_JSON) with argon2 hash fields (ED-25).
- [ ] Pricing table model for LLM providers with verified_date (ED-07).
- [ ] .env.example updated to match the final key set exactly, placeholders inert.
- [ ] Tests: required-key failure messages, defaults, staff list parsing, pricing math.

## Out of scope
- Reading the config into feature modules (each module's ticket).

## Edge cases
- STAFF_USERS_JSON malformed: fail at startup with a clear error, never at request time.
- Empty REDIS_URL in tests: cache layer disabled mode (EC-F-07 path).

## Verification
- [ ] pytest tests/unit/test_config.py green.
- [ ] Importing settings twice returns the same object (cached).

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] SPEC Section 18 and settings match key for key
