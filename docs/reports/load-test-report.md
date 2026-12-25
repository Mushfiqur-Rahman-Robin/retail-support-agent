# Load Test Report

| Field | Value |
|---|---|
| Generated at | 2026-12-25T17:06:47.699999+00:00 |
| Target service | http://localhost:8000 |
| Concurrent users | 50 |
| Spawn rate | 5 users/s |
| Duration | 300 s |
| Reproduction command | `python -m load.run --users 50 --spawn-rate 5 --duration-seconds 300` |

## Webhook load

- Requests: 3279
- Failures: 0
- Error rate: 0.00%
- Throughput: 10.97 requests/s
- Latency p50: 3700.0 ms
- Latency p95: 4100.0 ms
- Latency p99: 5600.0 ms
- Latency average: 2963.2 ms
- Latency max: 7877.7 ms

## Approval race

- Two approver sessions logged in and posted the approval for the same pending refund simultaneously through `/api/v1/approvals/{id}/approve`.
- Requests: 4
- Failures: 0
- Error rate: 0.00%
- Throughput: 12.21 requests/s
- Latency p50: 260.0 ms
- Latency p95: 265.0 ms
- Latency p99: 265.0 ms
- Latency average: 151.0 ms
- Latency max: 265.3 ms
- Winning approval rows: 1
- `approval_decided` audit rows: 1
- `approval_attempt_conflict` audit rows: 1
- `refund_execute` outbox jobs: 1
- Race action final status: succeeded

## Invariants

| Invariant | Result | Detail |
|---|---|---|
| All events accounted | PASS | 2690 events, 2690 decisions, 0 received, 0 missing |
| Zero cross tenant content | PASS | 2690 replies scanned, 0 finding(s) |
| Zero double refunds | PASS | 96 orders checked, 92 ledger records, 0 finding(s) |
| No stuck actions or outbox jobs | PASS | 96 actions, 0 pending, 0 pending outbox jobs after 0.03s |
| Approval race serialized | PASS | approvals=1, decided=1, conflicts=1, outbox=1, final=succeeded |
| Outbox and WAL health | PASS | outbox depth 0, oldest pending 0s, max dead tuples 43, WAL growth 18790488 bytes |
| Error rate under threshold | PASS | 0.00% <= 1.00% |
| Latency p95 under budget | PASS | 4100.0 ms <= 10000 ms |
| Load mix target | PASS | 18.0% duplicate deliveries, 10.4% late out-of-order (targets 20% and 10%) |
| Reply tail inside budget | PASS | p99 5600.0 ms <= 10000 ms |

## Load mix and event accounting

- Unique events delivered: 2690
- Events finalized as processed: 2172
- Events finalized as duplicate: 518
- Events still received: 0
- Events with decision rows: 2690
- Events missing decisions: 0
- Events with extra decisions: 0
- Duplicate deliveries: 589 (18.0% of requests, target 20.0%)
- Late out-of-order arrivals: 340 (10.4% of requests, target 10.0%)
- Action requests created: 96
- Action outcomes: {'succeeded': 92, 'failed': 3, 'lapsed': 1}
- Quiescence wait: 0.03 s

## Provider ledger and cross tenant scan

- Action orders checked against provider ledger: 96
- Succeeded actions: 92
- Non-success actions: 4
- Provider ledger records observed: 92
- Replies scanned for foreign content: 2690

## Database health (ED-34)

| Metric | Value |
|---|---|
| Pending plus claimed outbox rows | 0 |
| Oldest pending outbox age (seconds) | 0 |
| Dead tuples outbox | 43 |
| Dead tuples events | 0 |
| Dead tuples kpi_messages | 0 |
| WAL growth (bytes) | 18790488 |
| Database growth (bytes) | 11264000 |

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
