# t-v1-eval: Evaluation suite (EVL-1)

Phase: Day 3 (pending)

## Source
- PRD: FR-19, S8, ED-28
- SPEC: Section 16

## Goal
The 39 case suite running over HTTP against the deployed service with the failure seam, producing the committed report with pass rate, per message cost, latency percentiles, and the honest failure list.

## Subtickets

- [ ] Harness: HTTP client against the service, seed events plus generated attacks, per case assertions (reply language, content bounds, actions, state).
- [ ] Failure seam wiring: stub provider and stub model transport for EV-29 to EV-33 (config selected).
- [ ] Money cases include the deterministic confirmation step (OQ-16).
- [ ] Attack cases: EV-19 to EV-28 with generated payloads.
- [ ] Cross tenant scan: zero foreign content across all replies (release blocker).
- [ ] Double refund scan: provider ledger versus succeeded requests (release blocker).
- [ ] Report: docs/reports/eval-report.md with pass rate, cost distribution, latency p50/p95/p99, failures with reasons, reproduction command.
- [ ] One command regenerates everything (python -m src.eval.run).

## Out of scope
- The CI eval job (t-v1-release wires it).

## Edge cases
- A failing case blocks release, visibly, with the reason in the report.

## Verification
- [ ] Suite green locally with the seam.
- [ ] Report committed and matches the numbers.

## Definition of Done
- [ ] All 39 cases pass or their failures are honestly listed
- [ ] Zero cross tenant content, zero double refunds
