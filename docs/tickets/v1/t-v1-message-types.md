# t-v1-message-types: persisted message content types and advisory photo gate clarification (MSG-1)

Phase: Day 3 (owner polish, complete locally)

## Source
- Owner instruction 2026-12-26: keep conversation or message type text, image, voice or mixed with included kinds in the database, check photo gate alignment with PRD and SPEC, and keep all documentation and owner actions current.
- SPEC Section 4.9, Section 6, Section 7, FR-04, FR-09, FR-19, FR-23, ED-52, ED-53, ED-63, ED-65.

## Goal
Every stored event records its original customer input type and exact included kinds, migration backfills existing rows, provenance exposes the classification, and the advisory photo gate is documented honestly against PRD and SPEC without changing the owner-approved soft behavior.

## Subtickets

- [x] Domain enums `MessageType` (text, image, voice, mixed) and `MessageInputKind` (text, image, voice) plus deterministic classification of original customer inputs before internal transcription. Voice only stays voice even when transcript text is stored. Evidence: src/domain/message_types.py, tests/unit/test_message_types.py.
- [x] Additive migration 0005 adds `message_type` and `message_kinds` to events with NOT NULL defaults, consistency check, tenant scoped index and backfill for existing rows recognizing voice typed note content. Evidence: src/alembic/versions/0005_message_types_media_usage.py, tests/integration/test_migrations.py.
- [x] Intake computes classification at normalization, persists it on event insert and reads it back on StoredEvent. Evidence: src/api/main.py, src/agents/supervisor.py, src/infrastructure/intake_repository.py, tests/integration/test_bonus_media.py.
- [x] Expose message type and kinds in refund provenance and decision audit API responses and render them on the provenance page. Evidence: src/observability/analytics.py, frontend/templates/provenance.html, tests/integration/test_analytics.py.
- [x] Clarify the photo gate alignment and correct the PRD wording: the product owner confirmed on 2026-12-26 that the soft behavior is intended and directed the PRD to be corrected. PRD FR-09, the PRD media provider note, the bonus table and EV-01 plus SPEC 4.9 now state that Aurora damaged claims request a damage photo and record an advisory vision verdict when supplied, not a hard gate. Behavior remains soft as instructed, with no hard refund or staff approval block and no automatic exchange action. Evidence: docs/PRD.md, docs/SPEC.md 4.9, docs/ENGINEERING_DECISIONS.md ED-65, docs/MUST_DO_CHECKS.md Section 6h.
- [x] Refresh docs, tickets, traceability, planning, index, AI tooling, MUST_DO_CHECKS, local test sheet and owner actions. Evidence: docs/ENGINEERING_DECISIONS.md, docs/PRD.md, docs/SPEC.md, docs/RUNBOOK.md, docs/ARCHITECTURE.md, README.md, docs/CHANGELOG.md, docs/TASKS.md, docs/tickets/v1/README.md, docs/TRACEABILITY_MATRIX.md, docs/PLANNING.md, docs/index.md, docs/AI_TOOLING.md, docs/MUST_DO_CHECKS.md, `.test-questions.local.md`, `.owner-actions.local.md`.

## Out of scope
- Changing money behavior, hard blocking refunds without a photo, executing exchange actions or altering evaluation and load fixtures for a hard gate.
- Per conversation aggregate columns on conversations table. Classification is stored per customer message event, which is the append only message record.

## Edge cases
- Text only, image only, voice only, text plus image, text plus voice, image plus voice and all three classify deterministically with unique canonical kinds.
- Empty input sets are rejected by the webhook boundary before classification.
- Same event id redeliveries replay the stored event without inserting a new classification row.
- Existing events before migration 0005 backfill text, image, voice or mixed accurately including historical voice plus typed text markers.

## Verification
- [x] Unit tests cover all seven combinations, empty rejection and canonical ordering. Evidence: tests/unit/test_message_types.py.
- [x] Integration tests cover database classification for text, image, voice, voice plus text, voice plus image, all three, and provenance output. Evidence: tests/integration/test_bonus_media.py, tests/integration/test_analytics.py.
- [x] Migration tests cover full upgrade and downgrade plus 0004 to head backfill of historical event types. Evidence: tests/integration/test_migrations.py.
- [x] Final local quality gates and end to end gate pass recorded. Evidence: pytest 592 passed, 1 skipped, 84.49% overall coverage, ruff, format, mypy, pyright, bandit, vulture, pip-audit, mkdocs strict, detect-secrets and node --check green, and `./e2e_implementation_verification.sh` PASS 58 FAIL 0 WARN 2 SKIP 2 on 2026-12-26.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Tests and docs updated in the same change
- [x] Owner actions file updated
- [x] Final quality gates green with evidence recorded
