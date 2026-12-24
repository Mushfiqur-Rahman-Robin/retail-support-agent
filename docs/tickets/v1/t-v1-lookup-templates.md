# t-v1-lookup-templates: Lookup and templates (LOOK-1)

Phase: Day 1 (pending)

## Source
- PRD: FR-06, ED-08, EC-A-08, EC-A-09
- SPEC: Sections 4.6, 10

## Goal
Order lookup with ambiguity handling, and the full template set in all three registers so every fallback path speaks the customer's language. Address change, handover and the confirmation gate belong to t-v1-actions.

## Subtickets

- [ ] Lookup handler: explicit refs and natural questions, scoped queries, ambiguity lists own orders or asks (EC-A-09), quarantined orders answer honestly (EC-A-11).
- [ ] Bare order id deterministic shortcut: read only status offer (Section 12 supervisor contract).
- [ ] Templates: refusal, error, not-found, unknown-status, clarify, handover-confirm, confirmation-quote, polite-prompt in bn, banglish, en under src/domain/templates/.
- [ ] Tests per case: EC-A-08 and EC-A-09 named tests, template language parity checks.

## Out of scope
- Money handlers (t-v1-money).

## Edge cases
- The bare order id shortcut follows the read only rule in PRD Section 12 (supervisor contract).

## Verification
- [ ] pytest green with the EC-A-08 and EC-A-09 tests.
- [ ] Template parity check: every template exists in all three registers (e2e gate check).

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Every EC-A case has a named test
