# t-v1-webhook-intake: Webhook, dedup, ordering, identity (WEB-1)

Phase: Day 1 (pending)

## Source
- PRD: FR-01, FR-02, FR-03, FR-04, ED-26, EC-M, EC-I
- SPEC: Sections 4.1 to 4.4, 10, 12.4

## Goal
The intake path: validate, dedup, order, guardrail pass-through wiring, identity normalization, contentless pre-screen, and the supervisor skeleton with the confirmation gate store.

## Subtickets

- [ ] POST /webhook: Pydantic envelope validation, text/plain and JSON bodies, 64 KiB cap, stable error codes, shared token optional.
- [ ] Event insert with unique (tenant, event_id): duplicate replay, collision rejection (EC-M-14), concurrent race resolved by the constraint.
- [ ] Conversation claim and ordering: seq rules, reorder window (30s default), seq reset detection, late path, per conversation serialization.
- [ ] Phone normalization to E.164 with operator prefix validation, identical for orders and events.
- [ ] Contentless pre-screen: no alphabetic content, templated polite prompt in the fallback language, zero model calls.
- [ ] Pending quote store on conversations (single action, TTL, deterministic affirmative match) per ED-26.
- [ ] Supervisor pipeline skeleton with station order per ARCHITECTURE Section 5, extensible for Day 2 stations.
- [ ] Rate limiting hook point (limiter lands with t-v1-cache-limits).
- [ ] App startup wiring: the api lifespan must NOT run ingestion itself (the compose app service already runs python -m src.cli.ingest at startup behind SEED_INGEST_ON_START), so no double ingestion path exists.
- [ ] Unit tests: every EC-M case mapped, integration tests: dedup race, ordering with the seed events, confirmation store.

## Out of scope
- Guardrail screens, intent extraction, handlers (their tickets).

## Edge cases
- EC-M-01 to EC-M-20 all covered by tests named after the case.

## Verification
- [ ] pytest green with the EC-M case names present.
- [ ] curl with an events.jsonl line returns the 200 shape of SPEC 4.1.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Every EC-M case has a named test
