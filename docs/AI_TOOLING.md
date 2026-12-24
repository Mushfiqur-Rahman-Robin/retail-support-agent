# AI Tooling Disclosure

This note says which AI coding tools helped build this repository, where they were used, where their output turned out to be wrong, and how the work stays verified anyway. It is written as a normal engineering transparency note and is updated as the build proceeds.

## Tools used

- OpenCode, a terminal coding agent, running the GLM model family. Used for documentation drafting, repository scaffolding, verification scripts, test ideas, and two independent audit passes over the requirements document.
- No other AI coding tools were used materially on this repository.

## Where it was used, and how it was verified

| Area | How the AI tools were used | How the output was verified |
|---|---|---|
| Product requirements (docs/PRD.md) | Drafted from the product brief and the product owner's instructions | Two independent audit passes, line by line against the shipped data, plus script verified counts. All findings fixed before review |
| Data analysis (orders.csv, events.jsonl, the incident log) | Wrote the recount and normalization scripts, summarized the incident log | The scripts were run and their outputs read directly. Every number in the documentation traces to a script run or a file read |
| Provider facts (caching behavior and pricing shape) | Collected current documentation claims | Recorded as configuration with a verification date, never hardcoded as truth in code |
| Engineering doc set (SPEC, ARCHITECTURE, SYSTEM_DESIGN, PLANNING, decisions, tickets, tooling) | Drafted and structured | Three independent audit passes (requirements alignment, cross document consistency, style and public readiness): 73 findings, all applied before review. The e2e gate, mkdocs strict build, compose validation and pre-commit run as recorded evidence |
| Configuration module (src/config, CFG-1) | Drafted the typed settings surface, the staff identity parsing and the LLM pricing table | Model ids and rates checked against the published provider pricing on 2026-12-24 through several independent price listings that all agreed, pinned with that date in src/config/pricing.py. 46 unit tests cover defaults, required key failures, staff parsing, production hardening and the cost formula |
| Schema and migrations (src/alembic, DATA-1) | Drafted the initial schema revision with the SPEC Section 6 tables, constraints, seeds and the append only audit enforcement | Applied live against the dev database and verified by 16 integration tests: migration up and down on a dedicated throwaway database, constraint violations and append-only failures asserted, autovacuum reloptions and the seed effective dates checked by catalog queries. The independent audit pass then caught a missing approvals concurrency guard and a fake green in the verification script, both fixed |
| Seed ingestion (src/cli, src/domain, SEED-1) | Drafted the cleaning pipeline, the idempotent ingestion command and the deterministic report | The pipeline was run live twice against the dev database: 185 raw rows resolving to 157 fixed, 2 rejected, 26 undecided with 182 stored orders, second run writing zero rows and a byte identical report, matching the PRD Section 9 inventory. 25 unit tests cover every cleaning rule plus the exact seed anomalies |
| Webhook intake (src/api, src/agents, WEB-1) | Drafted the FastAPI surface, the supervisor pipeline, the dedup and ordering logic and the confirmation store | 19 unit and 17 integration tests over the real app and database, including the concurrent dedup race, the out of order window and the confirmation match. The second audit pass found a live race defect in replay, an environment read outside config, and two ticket overclaims, all fixed and retested |
| Repository scaffolding and workflow rules | Composed configuration and standing rules | Checked by running the gates (lint, pre-commit, secret scans) before anything landed |

## Where it was wrong

Concrete examples caught during the documentation review, both corrected before approval:

1. The draft PRD stated that 24 order rows had a missing status. A recount script run over orders.csv found 27 raw rows, which become 26 unique orders once the exact duplicate aurora ORD-1010 row is deduped. The document now carries the verified numbers.
2. One audit pass claimed order ORD-2001 was a COD order, which would have broken the refund method rule for the flagship case. A direct check of orders.csv showed the payment method is bKash, so the claim was rejected and the rule was written against the real data instead.

## How the work stays verified

- Nothing lands from AI output without a check that can fail: lint, type checks, tests with coverage gates, secret scans, and the end-to-end verification script.
- Every factual claim in the documentation traces to a file, a script run, or a recorded decision. Claims that cannot be verified are raised as open questions instead of stated as fact.
- The product owner reviews every document and every merge. The final word on scope, safety, and release stays with the product owner.
- The public-ready rule (U-19 in docs/PRD.md) keeps this repository free of engagement context, and this disclosure is part of that standard: transparency about tooling, never a record of where the work came from commercially.
