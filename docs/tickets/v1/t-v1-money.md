# t-v1-money: Refund state machine and provider (MNY-1)

Phase: Day 2 (complete)

## Source
- PRD: FR-09, FR-12, R1, R2, ED-11, ED-23, ED-26, EC-Y
- SPEC: Section 12

## Goal
The money path: refund requests with the confirmation gate, the full state machine, the provider adapter with immutable idempotency keys, outcome classification, recovery sweeps, pruning, and ledger reconciliation.

## Subtickets

- [x] Refund request handler: eligibility from policy and status, threshold decision (strict above 2000, ED-11), amount always from the record (EC-Y-05), repeat request dedup (EC-Y-03). Evidence: src/agents/handlers/refund.py, tests/integration/test_money.py::TestRefundRequestFlow
- [x] State machine per SPEC 12.1 with all transitions audited, including the awaiting_confirmation and lapsed states (ED-26). Evidence: src/agents/supervisor.py, src/workers/refund_executor.py, audit transitions on every state change
- [x] Provider adapter: POST /refund with Idempotency-Key, GET /refunds reconciliation, strict timeouts (2s connect, 8s read), outcome classification per SPEC 12.2. Evidence: src/infrastructure/payments_adapter.py, tests/unit/test_payments_adapter.py
- [x] Worker loop: outbox claim batch SKIP LOCKED, lease 60s, attempts and backoff, max 2 retries, failure terminal with staff requeue (same request, same key). Evidence: src/workers/outbox.py, src/workers/refund_executor.py, tests/integration/test_money.py::TestRefundWorker. outbox finish and retry require the current claimed_by owner and status claimed. staff requeue POST /api/v1/approvals/{id}/requeue and approvals page button reuse the same request and idempotency key, provider_calls attempt numbers stay monotonic after a requeue and worker calls reuse the key. tests test_outbox_finish_requires_current_claim_owner, test_outbox_retry_requires_current_claim_owner and test_requeue_worker_reuses_key_with_monotonic_provider_attempts
- [x] Recovery sweep: on startup and schedule, resume pending and unknown, finish or report (EC-Y-13, EC-C-08, EC-C-04). Evidence: run_recovery_sweep, tests/integration/test_money.py recovery sweep tests. unknown reconciliation is bounded to MAX_REFUND_ATTEMPTS then held as failed for staff requeue without exceeding the attempt bound. tests test_worker_unknown_reconciliation_is_bounded_then_held and test_worker_unknown_hold_does_not_exceed_attempt_bound
- [x] Prune job: completed rows older than retention (ED-34). Evidence: run_outbox_prune, tests/integration/test_money.py::test_prune_deletes_only_old_completed_rows
- [x] Defect signals: 409 and 400 held and alerted, ledger mismatch held and alerted (EC-Y-21, EC-Y-22). Evidence: permanent 409/400 and ledger mismatch held and audited, tests test_worker_permanent_defect_is_held_never_retried, test_worker_ledger_mismatch_is_held_and_alerted
- [x] COD refund method wording per the recorded assumption (SPEC 12.3 rule 8). Evidence: refund_method_description, tests/integration/test_money.py::test_cod_refund_reply_says_mobile_account
- [x] Tests: every EC-Y case named, invariant test (at most one provider record per approved request under attempts, kills, redeliveries), chaos script kill-mid-refund with recovery assertion. Evidence: tests/integration/test_money.py, tests/unit/test_payments_adapter.py, scripts/chaos_drill.py, docs/reports/chaos-drill.log (PASS, one ledger record after kill and every provider call reused the immutable key)

## Out of scope
- Staff approval surface (t-v1-staff-approvals).

## Edge cases
- EC-Y-01 to EC-Y-22 all named tests.
- Kill during recovery sweep itself: claim lease expiry makes it safe (EC-C-04).

## Verification
- [x] pytest green with EC-Y named tests and the invariant test. Evidence: pytest tests/integration/test_money.py and tests/unit/test_payments_adapter.py passed. Core money and identity coverage gate coverage report --include=... --fail-under=85 passed in the e2e and CI gates
- [x] Chaos drill script green against the compose stack. Evidence: python -m scripts.chaos_drill PASS, docs/reports/chaos-drill.log

## Definition of Done
- [x] All subticket checkboxes checked with evidence. Every box ticked with the files and tests above
- [x] Invariant proven: no order can ever be refunded twice Evidence: test_invariant_same_key_ledger_holds_at_most_one_record, chaos drill ledger check, eval ledger scan and load ledger scan
