# t-v1-seed-ingestion: Seed data and cleaning report (SEED-1)

Phase: Day 1 (pending)

## Source
- PRD: FR-05, ED-06, EC-D-01 to EC-D-12
- SPEC: Section 4.5

## Goal
A byte identical copy of the invented sample data under data/seed/ with provenance in the docs, and a deterministic ingestion pipeline that produces the cleaning report with verified counts.

## Subtickets

- [ ] data/seed/ populated byte identical from the provided pack (orders.csv, policies, events.jsonl, mock_payments.py, pr/refund.py, incident), README provenance note in docs.
- [ ] Ingestion CLI (python -m src.cli.ingest) and startup task behind SEED_INGEST_ON_START.
- [ ] Cleaning rules per SPEC 4.5: phone normalization, date parsing (day first for slashes), rejects (negative total, impossible date, bad qty), quarantine (missing status, unknown values, non integral implied price), dedupe of exact rows.
- [ ] Ingestion run recorded (counts, sha256 of the file), report generated at docs/reports/data-cleaning-report.md by one command.
- [ ] Policy seeding into policy_versions preserving internal effective dates (aurora base 2026-03-01, notice 2026-11-15, bytekart 2026-10-10, greenleaf 2026-09-01).
- [ ] Re-ingest idempotency: second run changes nothing and regenerates the same report.
- [ ] Unit tests for every cleaning rule including the exact seed anomalies; integration test runs the pipeline against the database and asserts the report counts.

## Out of scope
- mock_payments runtime (compose service, t-v1-docker-ci).

## Edge cases
- EC-D-01 to EC-D-12 each have a test case.
- The report numbers must match the PRD inventory: 185 raw rows, aurora ORD-1010 exact duplicate, aurora ORD-1005 negative, bytekart ORD-1010 impossible date, 27 raw missing-status rows (26 unique after dedupe).

## Verification
- [ ] python -m src.cli.ingest produces the report with the verified counts.
- [ ] pytest tests covering every rule green.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Report committed and matches the PRD Section 9 inventory
