# Changelog

All notable changes to this project are documented here. The format follows Keep a Changelog, and versioning follows SemVer via commitizen.

## [Unreleased]

### Added

- Webhook intake (FR-01 to FR-04, WEB-1): the FastAPI app factory with the webhook, health and version routes, stable error codes and the optional shared token. The dedup authority sits on the events table with replay, collision rejection and race resolution, conversation claims carry the full seq ordering contract (reorder window, late path, seq reset), plus the shared E.164 phone normalization, the contentless pre-screen, the confirmation gate store with deterministic affirmative matching, the language detection tiers with the conversation fallback chain, and all eight reply templates in the three registers. 36 new tests (19 unit, 17 integration) over the real app and database.
- Seed ingestion pipeline (FR-05): the byte identical seed copy under data/seed/ with the provenance note in the RUNBOOK, the pure cleaning pipeline (src/domain/ingestion.py) with every SPEC Section 4.5 rule and the recorded bucket choices of ED-40, the idempotent ingestion command python -m src.cli.ingest with the repository writes and the deterministic cleaning report at docs/reports/data-cleaning-report.md. The seed run reproduces the PRD inventory exactly: 185 raw rows, 157 fixed, 2 rejected, 26 undecided, 182 order rows stored.
- Initial schema migration (src/alembic, revision 0001): all 16 SPEC Section 6 tables as Postgres enums and constraints, tenant scoped keys with ON DELETE RESTRICT everywhere, the append only audit_events enforcement (revoke plus trigger), aggressive autovacuum on the outbox and events tables (ED-34), the five ticket named indexes, and the seed rows for the three tenants and the four policy versions with their internal effective dates. The two SPEC unspecified enum value sets are recorded in ED-38.
- Typed configuration module (src/config): every SPEC Section 18 key parsed and validated at startup (ED-24), staff identity list with argon2id hash checks (ED-25), and the built-in LLM pricing table with provider rates verified on 2026-12-24 and pinned with that date (ED-07, ED-23).
- Rendered PNG figures for all eight system design diagrams (2x scale), generated from the committed Mermaid sources by scripts/render-diagrams.sh, and embedded in docs/SYSTEM_DESIGN.md so every viewer shows them identically (ED-35).

### Changed

- Seed audit fixes (0 blockers, 1 major, 8 minors, all applied): an unknown payment value now quarantines without storing instead of persisting a guessed payment method, an unknown tenant code and a missing item have explicit recorded resolutions (reject and quarantine with an empty item respectively), an item group with disagreeing unit prices quarantines every member instead of trusting the minimum, the cleaning report separates fixed changes from rejected and quarantined evidence and now names the deduplicated row, the compose startup ingestion runs behind SEED_INGEST_ON_START, and the verification script no longer flags the frozen seed mock's legitimate print statement.
- Day 1 audit fixes (0 blockers, 2 majors, 9 minors, all applied): the approvals table gains the SPEC Section 6 optimistic concurrency guard as a database level UNIQUE constraint, the verification script's prose semicolon check is repaired (its exit signal was discarded by a pipe, so it could never fail), the secrets baseline check becomes non-mutating through the hook form, three nullable columns are tightened per the SPEC convention, the REDIS_URL dev empty mode and the nullability resolutions are recorded in ED-39, and the marker scan ignores the mktemp placeholder syntax.
- Dev stack host ports remapped to Postgres 5434 and Redis 6381 (ED-37, owner decision): the original 5433 and 6380 belong to another project's running stack on this machine. MUST_DO_CHECKS Section 4 and the README quickstart carry the new values.
- Quickstart runs the stack through the compose app service (migrations, ingestion and server in one step), with host-side alternatives documented for the remapped ports.

### Added

- Product documentation set: PRD (approved baseline), SPEC, ARCHITECTURE, SYSTEM_DESIGN with Mermaid diagrams, PLANNING, ENGINEERING_DECISIONS (ED-01 to ED-36), MUST_DO_CHECKS, TASKS, the v1 ticket tree, TRACEABILITY_MATRIX, RUNBOOK, and the docs index.
- AI tooling disclosure (docs/AI_TOOLING.md) per U-20.
- Repository tooling: pyproject with lean runtime and dev dependency groups, generated requirement locks, pre-commit configuration, MkDocs configuration, secrets baseline, and the customized e2e verification gate.
- Infrastructure as code: Dockerfile, docker-compose.dev.yml, docker-compose.prod.yml, .dockerignore, nginx site with rate limit snippet, deploy and rollback scripts, and the CI v1 workflow (lint, types, security, tests, docs, image publish).
