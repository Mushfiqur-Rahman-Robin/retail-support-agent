# t-v1-actions: Cancel, address change, handover (ACT-1)

Phase: Day 2 (pending)

## Source
- PRD: FR-07, FR-08, FR-10, ED-09, ED-16, ED-26, EC-A
- SPEC: Sections 4.7, 4.8, 4.10, 12.4
- Note: this ticket owns FR-08 (address change), FR-10 (handover) and their EC-A cases, t-v1-lookup-templates owns lookup and the template files only.

## Goal
The three non-money action handlers with the confirmation gate on cancellation, policy silence routing, and multi-intent handling.

## Subtickets

- [ ] Cancel handler: policy per brand (ByteKart until shipped, GreenLeaf COD before delivery, Aurora handover), status driven, quote then deterministic affirmative execution, refusals and no-ops unconfirmed (ED-16).
- [ ] Address change handler: ByteKart pre-shipping only, parse and store, quote back, identical address no-op, shipped refusal with reason (EC-A-06), silence routed to handover (ED-09).
- [ ] Multi-intent: unambiguous intents handled separately, ambiguous clarified (EC-A-12). Handover handler: record, confirmation reply, duplicates acked (EC-A-10), policy silent routes (ED-09).
- [ ] Order state updates audited with actor rule and policy version.
- [ ] Unit and integration tests: EC-A-01 to EC-A-14 named, confirmation gate paths (quote, affirm, duplicate, decline, lapse, re-quote), policy silence routes.

## Out of scope
- Refund money path (t-v1-money).

## Edge cases
- Confirmation TTL expiry mid conversation (EC-A-14).
- Cancel of a quarantined order fails closed (EC-A-11).

## Verification
- [ ] pytest green with EC-A named tests including confirmation paths.
- [ ] Integration: quote then affirm executes exactly once.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Confirmation gate invariant: no cancellation executes without a deterministic affirmative
