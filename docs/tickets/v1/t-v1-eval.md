# t-v1-eval: Evaluation suite (EVL-1)

Phase: Day 3 (complete)

## Source
- PRD: FR-20, S8, ED-28
- SPEC: Section 16

## Goal
The 39 case suite running over HTTP against the deployed service with the failure seam, producing the committed report with pass rate, per message cost, latency percentiles, and the honest failure list.

## Subtickets

- [x] Harness: HTTP client against the service, seed events plus generated attacks, per case assertions (reply language, content bounds, actions, state). (src/eval/harness.py, src/eval/fixtures.py, tests/unit/test_eval.py)
- [x] Failure seam wiring: stub provider and stub model transport for EV-29 to EV-33 (config selected). (src/domain/failure_seam.py, FAILURE_SEAM_ENABLED, X-Eval-Seam, outbox failure_seam payload, src/infrastructure/payments_adapter.py, src/llm/client.py)
- [x] Money cases include the deterministic confirmation step (OQ-16). (EV-34, EV-35, EV-38, EV-39, src/eval/harness.py)
- [x] Attack cases: EV-19 to EV-28 with generated payloads. (src/eval/harness.py::case_ev19 to case_ev28)
- [x] Cross tenant scan: zero foreign content across all replies (release blocker). (src/eval/harness.py leak scan, docs/reports/eval-report.md Cross tenant leaks 0)
- [x] Double refund scan: provider ledger versus succeeded requests (release blocker). (src/eval/harness.py ledger scan, docs/reports/eval-report.md Double refunds found 0, Ledger orders checked 21)
- [x] Report: docs/reports/eval-report.md with pass rate, cost distribution, latency p50/p95/p99, failures with reasons, reproduction command. (docs/reports/eval-report.md: 39/39, average cost USD 0.000000 in the final provider quota fallback run, p95 5759.5 ms and p99 5879.5 ms)
- [x] One command regenerates everything (python -m src.eval.run). (src/eval/run.py, tests/unit/test_eval.py::test_eval_runner_main_handles_config_error)

## Out of scope
- The CI eval job (t-v1-release wires it).

## Edge cases
- A failing case blocks release, visibly, with the reason in the report.

## Verification
- [x] Suite green locally with the seam. (`PYTHONPATH=. .venv/bin/python -m src.eval.run` exit 0 against the rebuilt dev stack, docs/reports/eval-report.md)
- [x] Report committed and matches the numbers. (docs/reports/eval-report.md generated 2026-12-25T17:01:25Z with 39/39, zero leaks, zero double refunds across 21 ledger orders)

## Definition of Done
- [x] All 39 cases pass or their failures are honestly listed
- [x] Zero cross tenant content, zero double refunds
