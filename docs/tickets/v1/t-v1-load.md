# t-v1-load: Load test (LOD-1)

Phase: Day 3 (pending)

## Source
- PRD: FR-21, R3
- SPEC: Section 17

## Goal
Locust scenarios proving 50 concurrent messages with duplicates, out-of-order arrivals, and an approval race, with post run invariants green and a committed report.

## Subtickets

- [ ] locustfile.py: 50 webhook users, 20 percent duplicates, 10 percent out-of-order seq, approval race task (two approvers, one request).
- [ ] Duration configurable, default 5 minutes.
- [ ] Post run invariant checks: zero double refunds, zero cross tenant content, all events accounted, no stuck pending actions, error rate under threshold.
- [ ] WAL and outbox health check after the run (ED-34 product owner condition): queue depth bounded, no unbounded growth.
- [ ] Report: docs/reports/load-test-report.md with throughput, p50/p95/p99, error rate, invariants, reproduction command.

## Out of scope
- CI scheduling of the load test (release task decides, heavy runs stay manual or nightly).

## Edge cases
- Provider random failures during load: covered by the invariants (the mock is the real mock in load runs, the seam stays for eval).

## Verification
- [ ] Load run green with all invariants.
- [ ] Report committed.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] 50 concurrent sustained with invariants green
