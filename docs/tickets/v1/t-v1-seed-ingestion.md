# t-v1-seed-ingestion: Seed data and cleaning report (SEED-1)

Phase: Day 1 (complete)

## Source
- PRD: FR-05, ED-06, EC-D-01 to EC-D-12
- SPEC: Section 4.5

## Goal
A byte identical copy of the invented sample data under data/seed/ with provenance in the docs, and a deterministic ingestion pipeline that produces the cleaning report with verified counts.

## Subtickets

- [x] data/seed/ populated byte identical from the source pack (orders.csv, policies, events.jsonl, mock_payments.py, pr/refund.py, incident), provenance note in the docs. (data/seed/ committed after a byte by byte cmp verification of all nine files, provenance note in docs/RUNBOOK.md Section 11)
- [x] Ingestion CLI (python -m src.cli.ingest) as the startup task behind SEED_INGEST_ON_START: the compose app service runs it at startup behind the flag (anything other than the literal false enables it), and the api lifespan hook must not run ingestion itself (recorded in t-v1-webhook-intake, ED-40). (docker-compose.dev.yml command, src/cli/ingest.py with run_ingestion())
- [x] Cleaning rules per SPEC 4.5: phone normalization, date parsing (day first for slashes), rejects (negative total, impossible date, bad qty), quarantine (missing status, unknown values, non integral implied price), dedupe of exact rows. (src/domain/ingestion.py with every rule and ED-40 for the choices SPEC leaves open, tests/unit/test_ingestion.py with a named test per rule)
- [x] Ingestion run recorded (counts, sha256 of the file), report generated at docs/reports/data-cleaning-report.md by one command. (ingestion_runs row per run, deterministic markdown render, verified byte identical across two runs)
- [x] Policy seeding into policy_versions preserving internal effective dates (aurora base 2026-03-01, notice 2026-11-15, bytekart 2026-10-10, greenleaf 2026-09-01). (the CLI re-asserts the file backed versions with ON CONFLICT DO NOTHING and the schema seed migration owns the aurora v1 base, ED-40, all four rows verified present with their dates)
- [x] Re-ingest idempotency: second run changes nothing and regenerates the same report. (verified live: second run wrote 0 order rows and the report sha1 was identical, tests/integration/test_seed_ingestion.py::test_second_run_is_idempotent_and_report_is_deterministic)
- [x] Unit tests for every cleaning rule including the exact seed anomalies, integration test runs the pipeline against the database and asserts the report counts. (tests/unit/test_ingestion.py 30 tests, tests/integration/test_seed_ingestion.py 4 tests)

## Out of scope
- mock_payments runtime (compose service, t-v1-docker-ci).

## Edge cases
- EC-D-01 to EC-D-11 have named cleaning tests including EC-D-08 conflicting payload quarantine and both payloads recorded in quality_flags conflict_payloads. EC-D-12 (refund eligibility delivery date anchor) is owned by t-v1-policy and t-v1-actions.
- The report numbers must match the PRD inventory: 185 raw rows, aurora ORD-1010 exact duplicate, aurora ORD-1005 negative, bytekart ORD-1010 impossible date, 27 raw missing-status rows (26 unique after dedupe).

## Verification
- [x] python -m src.cli.ingest produces the report with the verified counts. (185 raw, 157 fixed, 2 rejected, 26 undecided, 157 + 2 + 26 == 185, 182 order rows stored, verified live on 2026-12-25)
- [x] pytest tests covering every rule green. (199 collected, 198 passed, 1 skipped real-provider smoke, coverage 90 percent or higher at the Day 1 completion run)
- [x] Full gate battery green for this change: ruff lint and format, mypy strict, pyright strict, bandit, vulture, pip-audit, detect-secrets hook, mkdocs strict, e2e gate PASS 52 with the seed data checks now running. (run 2026-12-25)

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Report committed and matches the PRD Section 9 inventory (docs/reports/data-cleaning-report.md carries the 185/1/1/1 counts: 1 exact duplicate aurora ORD-1010, aurora ORD-1005 negative, bytekart ORD-1010 impossible date, 26 unique missing status orders)
