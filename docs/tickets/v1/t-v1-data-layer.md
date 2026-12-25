# t-v1-data-layer: Schema and migrations (DATA-1)

Phase: Day 1 (complete)

## Source
- PRD: FR-02, FR-19, ED-02, ED-19, ED-34
- SPEC: Section 6 data model

## Goal
The full schema as Alembic migrations, exactly matching SPEC Section 6, with tenant scoping and append only audit enforced at the database level.

## Subtickets

- [x] Alembic setup (alembic.ini at the repo root, async engine, env.py), initial migration with all Section 6 tables. (alembic.ini, src/alembic/env.py async engine from typed settings, src/alembic/versions/0001_initial_schema.py)
- [x] Enums: order status, payment method, decision intent, language, action status, provider outcome, staff role, outbox topic and status, audit actor. (migration ENUM_DDL, 19 Postgres enum types, the two unspecified value sets are recorded in ED-38)
- [x] Constraints: PK (tenant, order_id), UNIQUE (tenant, event_id), UNIQUE idempotency_key, FKs with the right ON DELETE behavior (domain rows never cascade away silently). (migration DDL, all domain FKs ON DELETE RESTRICT, tests/integration/test_constraints.py)
- [x] audit_events: UPDATE and DELETE revoked from the application role. (REVOKE in the migration plus an unconditional trigger that raises on UPDATE or DELETE, which also holds when the application role owns the table, ED-38 records the two layer design, tests TestAuditAppendOnly)
- [x] Outbox and events tables carry aggressive autovacuum storage parameters (ED-34). (WITH reloptions on both tables, verified by test_migrations.py)
- [x] Seed migration inserts tenants and the four policy versions with their internal effective dates. (SEED_POLICY_ROWS with parameterized inserts, tests/integration/test_migrations.py::test_seed_policy_versions_carry_the_internal_effective_dates)
- [x] Indexes: events (tenant, from_phone, seq), action_requests (status, next_retry_at), outbox (status, run_after), kpi (tenant, created_at), llm_usage (created_at). (ix_events_tenant_phone_seq, ix_action_requests_status_retry, ix_outbox_status_run_after, ix_kpi_messages_tenant_created, ix_llm_usage_created_at, plus the FK indexes)
- [x] Tests: migration up/down on a clean database, constraint violations raise, append only enforcement raises. (tests/integration/test_migrations.py on a dedicated throwaway database, tests/integration/test_constraints.py, 16 passed)

## Out of scope
- Repository functions (infrastructure tickets).

## Edge cases
- Migration drift: stop and ask, never hand edit (MUST_DO Section 4).
- Expand then contract pattern documented for future migrations. (migration docstring, docs/RUNBOOK.md Section 4)

## Verification
- [x] alembic upgrade head green on a clean database. (applied to the dev database and to the throwaway migration test database, 2026-12-24)
- [x] Integration tests insert, constrain, and append-only-fail as specified. (16 passed)

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Schema matches SPEC Section 6 column for column (all 16 tables of SPEC 6 exist in the migration, column lists follow the SPEC table definitions, the two unspecified enum value sets are fixed by ED-38)
