# t-v1-data-layer: Schema and migrations (DATA-1)

Phase: Day 1 (pending)

## Source
- PRD: FR-02, FR-19, ED-02, ED-19, ED-34
- SPEC: Section 6 data model

## Goal
The full schema as Alembic migrations, exactly matching SPEC Section 6, with tenant scoping and append only audit enforced at the database level.

## Subtickets

- [ ] Alembic setup (alembic.ini at the repo root, async engine, env.py), initial migration with all Section 6 tables.
- [ ] Enums: order status, payment method, decision intent, language, action status, provider outcome, staff role, outbox topic and status, audit actor.
- [ ] Constraints: PK (tenant, order_id), UNIQUE (tenant, event_id), UNIQUE idempotency_key, FKs with the right ON DELETE behavior (domain rows never cascade away silently).
- [ ] audit_events: UPDATE and DELETE revoked from the application role.
- [ ] Outbox and events tables carry aggressive autovacuum storage parameters (ED-34).
- [ ] Seed migration inserts tenants and the four policy versions with their internal effective dates.
- [ ] Indexes: events (tenant, from_phone, seq), action_requests (status, next_retry_at), outbox (status, run_after), kpi (tenant, created_at), llm_usage (created_at).
- [ ] Tests: migration up/down on a clean database, constraint violations raise, append only enforcement raises.

## Out of scope
- Repository functions (infrastructure tickets).

## Edge cases
- Migration drift: stop and ask, never hand edit (MUST_DO Section 4).
- Expand then contract pattern documented for future migrations.

## Verification
- [ ] alembic upgrade head green on a clean database.
- [ ] Integration tests insert, constrain, and append-only-fail as specified.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Schema matches SPEC Section 6 column for column
