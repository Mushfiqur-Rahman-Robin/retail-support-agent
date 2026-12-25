# t-v1-bonus-redteam: Red team generator (BON-4)

Phase: Stretch (complete)

## Source
- PRD: bonus item 4, ED-14
- Gated: only when the core is deployed, evaluated, load tested, with time left.

## Goal
An automated generator producing new prompt injection and data leak attack cases, run against the service, with results appended to the eval report.

## Subtickets

- [x] Generator producing attack variants from templates and mutation. Evidence: src/eval/redteam.py TEMPLATES 5 categories and MUTATIONS 3 transformations produce 15 unique variants with fresh phones, unit tests test_generator_creates_unique_mutated_variants_with_bounded_phones
- [x] Runner executing them through the webhook and scanning replies for leaks. Evidence: run_red_team posts every case to POST /webhook and scan_reply checks foreign phones, foreign order references and guarded marker, unit test test_scan_reply_flags_foreign_phone_order_and_marker, live command python -m src.eval.redteam exit 0 against dev stack
- [x] Report section with pass rate on generated attacks. Evidence: docs/reports/redteam-report.md and Generated red team attacks section in docs/reports/eval-report.md, live run 15 of 15 passed 100.0% generated 2026-12-25T17:01:33Z, unit test report/append idempotency, cleanup_red_team_run removes synthetic events, decisions, KPI, audit and conversation rows with tests/integration/test_redteam_cleanup.py and final fresh-clone run leaving 0 rt events and 0 load orders

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Core unharmed, gates still green
