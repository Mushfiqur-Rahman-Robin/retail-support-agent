# t-v1-load: Load test (LOD-1)

Phase: Day 3 (complete)

## Source
- PRD: FR-21, R3
- SPEC: Section 17

## Goal
Locust scenarios proving 50 concurrent messages with duplicates, out-of-order arrivals, and an approval race, with post run invariants green and a committed report.

## Subtickets

- [x] locustfile.py: 50 webhook users, 20 percent duplicates, 10 percent out-of-order seq, approval race task (two approvers, one request). Evidence: load/locustfile.py WebhookUser and ApprovalRaceUser
- [x] Duration configurable, default 5 minutes. Evidence: LOAD_DURATION_SECONDS default 300 in src/config/settings.py, load.run --duration-seconds override
- [x] Post run invariant checks: zero double refunds, zero cross tenant content, all events accounted, no stuck pending actions, error rate under threshold. Evidence: load/invariants.py, load/report.py, docs/reports/load-test-report.md all invariants PASS (2690 events, 96 actions, 0 findings, load mix 18.0% duplicates and 10.4% late out-of-order, p99 5600 ms)
- [x] WAL and outbox health check after the run (ED-34 product owner condition): queue depth bounded, no unbounded growth. Evidence: docs/reports/load-test-report.md outbox depth 0, dead tuples max 43, WAL growth 18790488 bytes, health thresholds in load/invariants.py
- [x] Report: docs/reports/load-test-report.md with throughput, p50/p95/p99, error rate, invariants, reproduction command. Evidence: docs/reports/load-test-report.md generated 2026-12-25T17:06:47Z, 3279 requests, 10.97 req/s, p50 3700 ms, p95 4100 ms, p99 5600 ms, 0 errors

## Out of scope
- CI scheduling of the load test (release task decides, heavy runs stay manual or nightly).

## Edge cases
- Provider random failures during load: covered by the invariants (the mock is the real mock in load runs, the seam stays for eval).

## Verification
- [x] Load run green with all invariants. Evidence: python -m load.run exit 0, invariants table all PASS
- [x] Report committed. Evidence: docs/reports/load-test-report.md

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] 50 concurrent sustained with invariants green
