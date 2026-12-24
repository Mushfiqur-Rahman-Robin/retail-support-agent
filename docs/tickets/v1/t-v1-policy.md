# t-v1-policy: Policy store and resolver (POL-1)

Phase: Day 2 (pending)

## Source
- PRD: FR-15, FR-14, R4, ED-09, ED-10, EC-P
- SPEC: Section 11

## Goal
Policy versioning without redeploy: immutable versions with effective dates, a resolver with deterministic tie breaks, structured fact extraction, publish API with validation, and cache invalidation on publish.

## Subtickets

- [ ] Publish endpoint (admin): content validation, effective_from validation, immutable insert, audit, future dates allowed (EC-P-08, EC-P-09).
- [ ] Resolver: newest effective_from <= decision time, tie break created_at then id (EC-P-11), in-flight decisions pinned (EC-P-12).
- [ ] Structured metadata extraction at publish: window days per category, damage hours, cancellation and address conditions, delivery estimates.
- [ ] Aurora notice semantics: sale item 3 days, others 10 days, sarees sale items in December (EV-13, EV-14).
- [ ] Seed versions loaded by the ingestion task (SEED-1 dependency).
- [ ] Cache namespace invalidation hook on publish (ED-32, EC-C-07).
- [ ] Version listing endpoint (viewer+).
- [ ] Tests: EC-P-01 to EC-P-12 named, resolver ordering, publish validation, invalidation call.

## Out of scope
- The semantic cache internals (t-v1-cache-limits).

## Edge cases
- Two versions same effective date: tie break deterministic and recorded (EC-P-11).
- Malformed publish: rejected, old version untouched (EC-P-09).

## Verification
- [ ] pytest green with EC-P named tests.
- [ ] Publish then ask: version recorded on the decision matches the effective date rule.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] A policy change needs no redeploy and every decision records its version
