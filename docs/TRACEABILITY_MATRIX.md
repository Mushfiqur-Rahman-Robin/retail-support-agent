# Traceability Matrix (v1)

Every requirement source maps to the ticket that implements it and the verification that proves it. Statuses are honest: pending until evidence exists. Maintained from the SPEC onward, updated in the same change as the work.

## Functional requirements

| Source | Requirement | Ticket(s) | Verification | Status |
|---|---|---|---|---|
| S3 | FR-01 webhook contract | t-v1-webhook-intake | SPEC 4.1 ACs, EC-M tests | pending |
| S6, R1 | FR-02 dedup | t-v1-webhook-intake | EC-M-01/02/14 tests | pending |
| S6 | FR-03 ordering | t-v1-webhook-intake | EC-M-03/04/17/18 tests | pending |
| S5 | FR-04 identity and isolation | t-v1-webhook-intake | EC-I tests, eval EV-06/20/21 | pending |
| S1 | FR-05 ingestion and report | t-v1-seed-ingestion | report counts, EC-D tests | pending |
| S2, S3 | FR-06 lookup | t-v1-lookup-templates | EC-A-08/09 tests | pending |
| S3 | FR-07 cancel | t-v1-actions | EC-A-01..04, OQ-16 tests | pending |
| S3 | FR-08 address change | t-v1-actions | EC-A-05..07, EC-A-13 | pending |
| S3, S4 | FR-09 refund request | t-v1-money | EC-Y-01..08 | pending |
| S3 | FR-10 handover | t-v1-actions | EC-A-10 | pending |
| S4, R3 | FR-11 approvals | t-v1-staff-approvals | EC-Y-14..17, load race | pending |
| R1, R2 | FR-12 provider integration | t-v1-money | EC-Y-09..13, EV-29..31, chaos | pending |
| S2 | FR-13 language mirroring | t-v1-llm-layer | EC-L tests | pending |
| S2, R4 | FR-14 policy grounding | t-v1-policy | EC-P tests, EV-13/14 | pending |
| R4 | FR-15 policy versioning | t-v1-policy | EC-P-07..12, AC-15 | pending |
| S5, U-02 | FR-16 guardrails | t-v1-guardrails | EC-S-01/02/09, EC-I-08 | pending |
| S5 | FR-17 isolation enforcement | t-v1-webhook-intake | eval leak scan | pending |
| S7, R7 | FR-18 failure behavior | t-v1-llm-layer | EC-F tests, EV-32/33 | pending |
| R5 | FR-19 audit | t-v1-analytics | provenance tests | pending |
| S8 | FR-20 evaluation | t-v1-eval | 39 case suite | pending |
| R3 | FR-21 load test | t-v1-load | load report invariants | pending |
| R6 | FR-22 release pipeline | t-v1-docker-ci, t-v1-release | CI green, rollback drill | pending |
| U-07 | FR-23 KPIs and tracing | t-v1-observability | log and span tests | pending |
| U-07 | FR-24 analytics page | t-v1-analytics | page and API tests | pending |
| R7 | FR-25 cost guard | t-v1-llm-layer | budget tests, eval report | pending |
| S4 | FR-26 staff access | t-v1-staff-approvals | EC-S-07 tests | pending |
| ED-02 | FR-26 outbox | t-v1-money | worker and prune tests | pending |

## Owner mandates

| Source | Mandate | Ticket(s) | Status |
|---|---|---|---|
| U-01, U-04, U-06 | Model agnostic layer, caching, prompt versioning | t-v1-llm-layer | pending |
| U-02 | Two guardrails | t-v1-guardrails | pending |
| U-03 | Redis roles | t-v1-cache-limits | pending |
| U-05 | Bounded retries | t-v1-money | pending |
| U-07, U-08 | Observability, idempotency (incl. deploy idempotency) | t-v1-observability, t-v1-money, t-v1-docker-ci | pending |
| U-09..U-11 | Lean code, tests, requirement groups | t-v1-tooling | pending |
| U-12 | MkDocs site | t-v1-tooling | pending |
| U-13 | AGENTS equals CLAUDE | t-v1-docs | pending |
| U-14 | Git flow and per push approval | standing (MUST_DO) | active |
| U-15 | e2e gate customized | t-v1-tooling | pending |
| U-16 | IaC | t-v1-docker-ci | pending |
| U-17 | Demo page | t-v1-readme-demo | pending |
| U-18 | Traceability | this file | active |
| U-19 | Publishable repository | standing | pending re-audit (style grill findings being fixed) |
| U-20 | AI tooling disclosure | t-v1-docs, t-v1-readme-demo | active |

## Companion deliverables

| Source | Deliverable | Ticket | Status |
|---|---|---|---|
| D1 | SCALING.md | t-v1-companion | pending |
| D2 | CODE_REVIEW.md | t-v1-companion | pending |
| D3 | TEAM_PLAN.md | t-v1-companion | pending |
| D4 | RELEASE_NOTES.md | t-v1-companion | pending |
| D5 | POSTMORTEM.md | t-v1-companion | pending |

## Release gate notes

Nothing here is claimed done before its evidence exists. The Day 0 rows (docs, tooling, docker CI) will be ticked in the phase that produces their files, with the gate outputs as evidence.
