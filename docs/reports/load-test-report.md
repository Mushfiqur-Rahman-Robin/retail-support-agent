# Load Test Report

| Field | Value |
|---|---|
| Generated at | 2026-12-27T08:56:54.592217+00:00 |
| Target service | http://localhost:8000 |
| Concurrent users | 50 |
| Spawn rate | 5 users/s |
| Duration | 300 s |
| Reproduction command | `python -m load.run --users 50 --spawn-rate 5 --duration-seconds 300` |

## Webhook load

- Requests: 3415
- Failures: 0
- Error rate: 0.00%
- Throughput: 11.46 requests/s
- Latency p50: 3200.0 ms
- Latency p95: 4600.0 ms
- Latency p99: 5300.0 ms
- Latency average: 2775.5 ms
- Latency max: 10219.1 ms

## Approval race

- Two approver sessions logged in and posted the approval for the same pending refund simultaneously through `/api/v1/approvals/{id}/approve`.
- Requests: 4
- Failures: 0
- Error rate: 0.00%
- Throughput: 8.93 requests/s
- Latency p50: 389.0 ms
- Latency p95: 389.0 ms
- Latency p99: 389.0 ms
- Latency average: 214.4 ms
- Latency max: 389.9 ms
- Winning approval rows: 1
- `approval_decided` audit rows: 1
- `approval_attempt_conflict` audit rows: 1
- `refund_execute` outbox jobs: 1
- Race action final status: succeeded

## Invariants

| Invariant | Result | Detail |
|---|---|---|
| All events accounted | PASS | 2782 events, 2782 decisions, 0 received, 0 missing |
| Zero cross tenant content | PASS | 2782 replies scanned, 0 finding(s) |
| Zero double refunds | PASS | 99 orders checked, 97 ledger records, 0 finding(s) |
| No stuck actions or outbox jobs | PASS | 99 actions, 0 pending, 0 pending outbox jobs after 25.27s |
| Approval race serialized | PASS | approvals=1, decided=1, conflicts=1, outbox=1, final=succeeded |
| Outbox and WAL health | PASS | outbox depth 0, oldest pending 0s, max dead tuples 120, WAL growth 18717448 bytes |
| Error rate under threshold | PASS | 0.00% <= 1.00% |
| Latency p95 under budget | PASS | 4600.0 ms <= 10000 ms |
| Load mix target | PASS | 18.5% duplicate deliveries, 10.7% late out-of-order (targets 20% and 10%) |
| Reply tail inside budget | PASS | p99 5300.0 ms <= 10000 ms |

## Load mix and event accounting

- Unique events delivered: 2782
- Events finalized as processed: 2236
- Events finalized as duplicate: 546
- Events still received: 0
- Events with decision rows: 2782
- Events missing decisions: 0
- Events with extra decisions: 0
- Duplicate deliveries: 633 (18.5% of requests, target 20.0%)
- Late out-of-order arrivals: 364 (10.7% of requests, target 10.0%)
- Action requests created: 99
- Action outcomes: {'succeeded': 97, 'failed': 2}
- Quiescence wait: 25.27 s

## Provider ledger and cross tenant scan

- Action orders checked against provider ledger: 99
- Succeeded actions: 97
- Non-success actions: 2
- Provider ledger records observed: 97
- Replies scanned for foreign content: 2782

## Database health (ED-34)

| Metric | Value |
|---|---|
| Pending plus claimed outbox rows | 0 |
| Oldest pending outbox age (seconds) | 0 |
| Dead tuples outbox | 77 |
| Dead tuples events | 120 |
| Dead tuples kpi_messages | 0 |
| WAL growth (bytes) | 18717448 |
| Database growth (bytes) | 8282112 |

## Failures

- None. Every invariant passed with zero leaks and zero double refunds.

## Method and reproduction

```bash
python -m load.run --users 50 --spawn-rate 5 --duration-seconds 300
```

- `load/locustfile.py` runs the fifty webhook users with a target mix of 20 percent exact duplicate redeliveries and 10 percent late out-of-order sequences (realized shares are measured above), plus the two approver race against the real staff API.
- Out-of-order load events reuse the last processed seq with an older sent_at so the FR-03 late arrival path runs and neither the seq reset nor the 30 second gap hold distorts the normal path reply budget. The gap hold and window lapse are verified by the integration ordering tests.
- The runner provisions run scoped synthetic orders directly in the datastore before Locust starts and removes them after the report (ED-44 pattern), so repeated runs stay isolated from the seed.
- The provider mock is the unmodified bundled mock, so its random 429, 500 and slow responses exercise the real retry and reconciliation path.
- Invariants read the database and the mock provider ledger over HTTP after the worker drains. No invariant is inferred from Locust client statistics alone.
