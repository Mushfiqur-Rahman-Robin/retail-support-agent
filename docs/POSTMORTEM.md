# Postmortem: double refunds on 18 December

## Summary

On the night of 18 December a finance review found 12 orders that had been refunded twice. The duplicated amount was BDT 16,510, against BDT 33,020 gross issued across those 12 orders. All double refunded amounts were below BDT 2,000, so the automatic approval path handled them with no second human gate. The 12 orders were ORD-3007 (BDT 1,900), ORD-3020 (1,600), ORD-3033 (1,900), ORD-3046 (1,600), ORD-3059 (650), ORD-3004 (820), ORD-3013 (1,600), ORD-3022 (1,450), ORD-3031 (1,900), ORD-3040 (820), ORD-3049 (820) and ORD-3058 (1,450).

## What happened

The worker log shows two different double refund paths in the same night.

- Slow model redelivery affected five orders worth BDT 7,650: ORD-3007, ORD-3020, ORD-3033, ORD-3046 and ORD-3059. The queue visibility timeout was 30 seconds while a model call took 41 seconds. The message became visible again and another worker picked it up while the first worker was still finishing, so both workers executed the refund.
- Timeout blind retry affected seven orders worth BDT 8,860: ORD-3004, ORD-3013, ORD-3022, ORD-3031, ORD-3040, ORD-3049 and ORD-3058. The payment call timed out on the client after 5 seconds, but the provider completed the refund about 8 seconds after receiving the request. The worker treated the timeout as a failure and retried into a second completed refund.

## Root causes

- The queue visibility timeout was shorter than the model latency, so normal model slowness caused duplicate processing.
- Message processing was not idempotent. There was no dedup on the message identity and no per conversation lock, so two workers could process the same request at the same time.
- Refund calls carried no idempotency key. The provider could not detect a repeated request, so a retry created a new refund record.
- Timeouts were treated as failures. The client timeout was smaller than the provider slow path, and the worker retried blindly instead of treating the outcome as unknown.
- No reconciliation step consulted the provider ledger before retrying or changing state.
- The refund request state was not persisted in the same transaction as the effect, so a crash or redelivery lost the knowledge that money might already have moved.

## Immediate fix

We stopped the automatic refund worker, identified every duplicate pair from the worker log and the provider ledger, reconciled each order to a single refund, and recovered the BDT 16,510 duplicated amount from the provider settlement. We also held refund processing for the affected period until the ledger and order records matched.

## Permanent fix

The system now records the refund request in `action_requests` with an immutable idempotency key created when the row is created, and the reply path never waits on the payment provider. Events are unique on `(tenant, event_id)` with the database as the dedup authority. Each conversation is serialized with a row level claim, so two workers cannot interleave one customer's effects. An approved refund is written to a transactional outbox in the same database transaction that changes the action state. The worker claims jobs with `SKIP LOCKED` and a lease longer than the model timeout, retries 429 and 500 at most twice with backoff and the same key, treats a timeout as unknown, and reconciles through the provider ledger or the same key before moving the state. A 400, 409 or ledger mismatch is held for staff and never retried. Every transition is written to the append only audit log, and the recovery sweep runs on startup and on a schedule so a kill mid refund finishes or reports honestly with exactly one provider record per approved request.
