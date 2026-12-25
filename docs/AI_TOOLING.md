# AI Tooling Disclosure

This note says which AI coding tools helped build this repository, where they were used, where their output turned out to be wrong, and how the work stays verified anyway. It is written as a normal engineering transparency note and is updated as the build proceeds.

## Tools used

- OpenCode, a terminal coding agent, running GLM and DeepSeek model families across its sessions. Used for documentation drafting, repository scaffolding, verification scripts, test ideas, implementation, and independent audit passes over the requirements, doc set and Day 1 code.
- No other AI coding tools were used materially on this repository.

## Where it was used, and how it was verified

| Area | How the AI tools were used | How the output was verified |
|---|---|---|
| Product requirements (docs/PRD.md) | Drafted from the product brief and the product owner's instructions | Two independent audit passes, line by line against the shipped data, plus script verified counts. All findings fixed before review |
| Data analysis (orders.csv, events.jsonl, the incident log) | Wrote the recount and normalization scripts, summarized the incident log | The scripts were run and their outputs read directly. Every number in the documentation traces to a script run or a file read |
| Provider facts (caching behavior and pricing shape) | Collected current documentation claims | Recorded as configuration with a verification date, never hardcoded as truth in code |
| Engineering doc set (SPEC, ARCHITECTURE, SYSTEM_DESIGN, PLANNING, decisions, tickets, tooling) | Drafted and structured | Three independent audit passes (requirements alignment, cross document consistency, style and public readiness): 73 findings, all applied before review. The e2e gate, mkdocs strict build, compose validation and pre-commit run as recorded evidence |
| Configuration module (src/config, CFG-1) | Drafted the typed settings surface, the staff identity parsing and the LLM pricing table | Model ids and rates checked against the published provider pricing on 2026-12-25 through several independent price listings that all agreed, pinned with that date in src/config/pricing.py. 49 unit tests cover defaults, required key failures, provider selection, derived timeouts, staff parsing, production hardening and the cost formula |
| Schema and migrations (src/alembic, DATA-1) | Drafted the initial schema revision with the SPEC Section 6 tables, constraints, seeds and the append only audit enforcement | Applied live against the dev database and verified by 16 integration tests: migration up and down on a dedicated throwaway database, constraint violations and append-only failures asserted, autovacuum reloptions and the seed effective dates checked by catalog queries. The independent audit pass then caught a missing approvals concurrency guard and a fake green in the verification script, both fixed |
| Seed ingestion (src/cli, src/domain, SEED-1) | Drafted the cleaning pipeline, the idempotent ingestion command and the deterministic report | The pipeline was run live twice against the dev database: 185 raw rows resolving to 157 fixed, 2 rejected, 26 undecided with 182 stored orders, second run writing zero rows and a byte identical report, matching the PRD Section 9 inventory. 30 unit tests cover every cleaning rule plus the exact seed anomalies, with the EC-D-08 conflicting payload quarantine and reason accumulation added by the Day 1 audit |
| Webhook intake (src/api, src/agents, WEB-1) | Drafted the FastAPI surface, the supervisor pipeline, the dedup and ordering logic and the confirmation store | 29 unit and 25 integration tests over the real app and database, including the concurrent dedup race, the out of order window, the lapse path claim and monotonic seq, seq reset, late state lookup and the confirmation match. The second audit pass found a live race defect in replay, an environment read outside config, and two ticket overclaims, all fixed and retested. The Day 1 completion audit then found the lapse path missing its claim, the late reply still a placeholder, lax event sequence typing, collision status mutation and a bare raise, all fixed and retested |
| LLM layer (src/llm, LLM-1) | Drafted the adapters, prompt store, structured repair, fallback chain, budget guard, pricing cost recording and the live provider checks | 14 collected tests cover cost math, repair, fallback order, budget isolation, embeddings parsing, retries, timeout and provider selection with fake transports. The real provider smoke skips honestly without a key. The Day 1 audit found the embeddings adapter broken and untested, hardcoded timeouts, the shared budget race, owned-provider wiring gaps and missing failed-call usage rows, all fixed with tests |
| Order lookup (src/agents/handlers, LOOK-1) | Drafted the ownership scoped lookup, ambiguity handling, deterministic reply and composer fallback | 7 integration tests cover own order facts, unknown and cross phone non-leak, quarantined localized template, bare order id shortcut and model down fallback |
| Observability (src/observability, OBS-1) | Drafted structured JSON logging with required masked fields, OTLP traces and logs, the SPEC 15.2 span vocabulary, KPI and usage writers in the decision transaction, telemetry context and masking utilities | 15 unit and 6 integration tests cover log shape, secret redaction, phone masking, span chain and service name, OTLP unset no-op, OTLP header config, KPI contents, duplicate replay, real fallback chain usage rows with decision ids and cost, and masked request logs |
| Day 1 completion audit and fixes | Ran an independent read-only audit subagent over Day 1 against PRD, SPEC, ARCHITECTURE, decisions and tickets, then applied the verified findings | The audit reported 3 blockers and 14 majors plus minor findings. All code and doc findings were fixed and covered by the 199 collected tests (198 passed, 1 honestly skipped), lint, types, security, docs and e2e gates. Open owner gates for history rewrite and locked PLANNING status updates are recorded in the traceability matrix |
| Repository scaffolding and workflow rules | Composed configuration and standing rules | Checked by running the gates (lint, pre-commit, secret scans) before anything landed |

## Where it was wrong

Concrete examples caught during the documentation review, both corrected before approval:

1. The draft PRD stated that 24 order rows had a missing status. A recount script run over orders.csv found 27 raw rows, which become 26 unique orders once the exact duplicate aurora ORD-1010 row is deduped. The document now carries the verified numbers.
2. One audit pass claimed order ORD-2001 was a COD order, which would have broken the refund method rule for the flagship case. A direct check of orders.csv showed the payment method is bKash, so the claim was rejected and the rule was written against the real data instead.
3. The Day 1 progress ticket claimed the tracked-file U-19 scan covered git history. The completion audit verified that ancestor commits aaf5547 and 0948da4 still contain a removed phrase in docs/tickets/v1/README.md, so the claim was corrected and the history rewrite is recorded as an owner gate instead of being claimed done.
4. The doc set claimed EC-D-08 conflicting payloads were implemented while ED-40 recorded first-wins behavior. The audit caught the contradiction with the locked PRD and the rule was restored with a test and a dated ED-40 amendment.

## How the work stays verified

- Nothing lands from AI output without a check that can fail: lint, type checks, tests with coverage gates, secret scans, and the end-to-end verification script.
- Every factual claim in the documentation traces to a file, a script run, or a recorded decision. Claims that cannot be verified are raised as open questions instead of stated as fact.
- The product owner reviews every document and every merge. The final word on scope, safety, and release stays with the product owner.
- The public-ready rule (U-19 in docs/PRD.md) keeps this repository free of engagement context, and this disclosure is part of that standard: transparency about tooling, never a record of where the work came from commercially.
