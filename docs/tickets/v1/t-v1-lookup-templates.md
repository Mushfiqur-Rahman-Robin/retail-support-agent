# t-v1-lookup-templates: Lookup and templates (LOOK-1)

Phase: Day 1 (pending)

## Source
- PRD: FR-06, FR-10, ED-08, ED-10, EC-A-08, EC-A-09
- SPEC: Sections 4.6, 4.10, 10

## Goal
Order lookup with ambiguity handling, handover records, and the full template set in all three registers so every fallback path speaks the customer's language.

## Subtickets

- [ ] Lookup handler: explicit refs and natural questions, scoped queries, ambiguity lists own orders or asks (EC-A-09), quarantined orders answer honestly (EC-A-11).
- [ ] Bare order id deterministic shortcut: read only status offer (Section 12 supervisor contract).
- [ ] Handover handler: record, confirmation reply, duplicates acked (EC-A-10), policy silent routes (ED-09).
- [ ] Templates: refusal, error, not-found, unknown-status, clarify, handover-confirm, confirmation-quote, polite-prompt in bn, banglish, en under src/domain/templates/.
- [ ] Multi-intent path: handle unambiguous intents separately or clarify (EC-A-12).
- [ ] Tests per case: EC-A-01 to EC-A-14 named tests, template language checks.

## Out of scope
- Money handlers (t-v1-money).

## Edge cases
- EC-A-05 to EC-A-07 address change paths land here (ByteKart rule, ED-09 silence routing).

## Verification
- [ ] pytest green with EC-A named tests.
- [ ] Template parity check: every template exists in all three registers (e2e gate check).

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Every EC-A case has a named test
