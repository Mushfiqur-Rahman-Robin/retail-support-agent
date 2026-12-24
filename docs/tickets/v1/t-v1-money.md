# t-v1-money: Refund state machine and provider (MNY-1)

Phase: Day 2 (pending)

## Source
- PRD: FR-09, FR-12, R1, R2, ED-11, ED-23, ED-26, EC-Y
- SPEC: Section 12

## Goal
The money path: refund requests with the confirmation gate, the full state machine, the provider adapter with immutable idempotency keys, outcome classification, recovery sweeps, pruning, and ledger reconciliation.

## Subtickets

- [ ] Refund request handler: eligibility from policy and status, threshold decision (strict above 2000, ED-11), amount always from the record (EC-Y-05), repeat request dedup (EC-Y-03).
- [ ] State machine per SPEC 12.1 with all transitions audited, including the awaiting_confirmation and lapsed states (ED-26).
- [ ] Provider adapter: POST /refund with Idempotency-Key, GET /refunds reconciliation, strict timeouts (2s connect, 8s read), outcome classification per SPEC 12.2.
- [ ] Worker loop: outbox claim batch SKIP LOCKED, lease 60s, attempts and backoff, max 2 retries, failure terminal with staff requeue (same request, same key).
- [ ] Recovery sweep: on startup and schedule, resume pending and unknown, finish or report (EC-Y-13, EC-C-08, EC-C-04).
- [ ] Prune job: completed rows older than retention (ED-34).
- [ ] Defect signals: 409 and 400 held and alerted, ledger mismatch held and alerted (EC-Y-21, EC-Y-22).
- [ ] COD refund method wording per the recorded assumption (SPEC 12.3 rule 8).
- [ ] Tests: every EC-Y case named, invariant test (at most one provider record per approved request under attempts, kills, redeliveries), chaos script kill-mid-refund with recovery assertion.

## Out of scope
- Staff approval surface (t-v1-staff-approvals).

## Edge cases
- EC-Y-01 to EC-Y-22 all named tests.
- Kill during recovery sweep itself: claim lease expiry makes it safe (EC-C-04).

## Verification
- [ ] pytest green with EC-Y named tests and the invariant test.
- [ ] Chaos drill script green against the compose stack.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Invariant proven: no order can ever be refunded twice
