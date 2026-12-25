# Load Test Report

| Field | Value |
|---|---|
| Generated at | 2026-12-25T08:50:48.740311+00:00 |
| Target service | http://localhost:8000 |
| Concurrent users | 50 |
| Spawn rate | 5 users/s |
| Duration | 300 s |
| Reproduction command | `python -m load.run --users 50 --spawn-rate 5 --duration-seconds 300` |

## Webhook load

- Requests: 2893
- Failures: 0
- Error rate: 0.00%
- Throughput: 9.67 requests/s
- Latency p50: 3800.0 ms
- Latency p95: 4500.0 ms
- Latency p99: 30000.0 ms
- Latency average: 3559.2 ms
- Latency max: 30512.2 ms

## Approval race

- Two approver sessions logged in and posted the approval for the same pending refund simultaneously through `/api/v1/approvals/{id}/approve`.
- Requests: 4
- Failures: 0
- Error rate: 0.00%
- Throughput: 10.64 requests/s
- Latency p50: 300.0 ms
- Latency p95: 300.0 ms
- Latency p99: 300.0 ms
- Latency average: 176.2 ms
- Latency max: 302.2 ms
- Winning approval rows: 1
- `approval_decided` audit rows: 1
- `approval_attempt_conflict` audit rows: 1
- `refund_execute` outbox jobs: 1
- Race action final status: succeeded

## Invariants

| Invariant | Result | Detail |
|---|---|---|
| All events accounted | PASS | 2526 events, 2526 decisions, 0 received, 0 missing |
| Zero cross tenant content | PASS | 2526 replies scanned, 0 finding(s) |
| Zero double refunds | PASS | 85 orders checked, 81 ledger records, 0 finding(s) |
| No stuck actions or outbox jobs | PASS | 85 actions, 0 pending, 0 pending outbox jobs after 0.03s |
| Approval race serialized | PASS | approvals=1, decided=1, conflicts=1, outbox=1, final=succeeded |
| Outbox and WAL health | PASS | outbox depth 0, oldest pending 0s, max dead tuples 179, WAL growth 19595936 bytes |
| Error rate under threshold | PASS | 0.00% <= 1.00% |
| Latency p95 under budget | PASS | 4500.0 ms <= 10000 ms |

## Load mix and event accounting

- Unique events delivered: 2526
- Events finalized as processed: 2171
- Events finalized as duplicate: 355
- Events still received: 0
- Events with decision rows: 2526
- Events missing decisions: 0
- Events with extra decisions: 0
- Late out-of-order arrivals: 40
- Action requests created: 85
- Action outcomes: {'succeeded': 81, 'failed': 2, 'lapsed': 2}
- Quiescence wait: 0.03 s

## Provider ledger and cross tenant scan

- Action orders checked against provider ledger: 85
- Succeeded actions: 81
- Non-success actions: 4
- Provider ledger records observed: 81
- Replies scanned for foreign content: 2526

## Database health (ED-34)

| Metric | Value |
|---|---|
| Pending plus claimed outbox rows | 0 |
| Oldest pending outbox age (seconds) | 0 |
| Dead tuples outbox | 83 |
| Dead tuples events | 179 |
| Dead tuples kpi_messages | 0 |
| WAL growth (bytes) | 19595936 |
| Database growth (bytes) | 7872512 |

## Failures

- None. Every invariant passed with zero leaks and zero double refunds.

## Method and reproduction

```bash
python -m load.run --users 50 --spawn-rate 5 --duration-seconds 300
```

- `load/locustfile.py` runs the fifty webhook users with 20 percent exact duplicate redeliveries and 10 percent late out-of-order sequences, plus the two approver race against the real staff API.
- Out-of-order load events use the FR-03 late arrival path (seq at or below the last processed seq) so the bounded reorder gap hold does not distort the normal path reply budget. The gap hold and window lapse are verified by the integration ordering tests.
- The runner provisions run scoped synthetic orders directly in the datastore before Locust starts and removes them after the report (ED-44 pattern), so repeated runs stay isolated from the seed.
- The provider mock is the unmodified bundled mock, so its random 429, 500 and slow responses exercise the real retry and reconciliation path.
- Invariants read the database and the mock provider ledger over HTTP after the worker drains. No invariant is inferred from Locust client statistics alone.
