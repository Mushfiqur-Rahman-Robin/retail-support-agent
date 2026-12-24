# TASKS - Retail Support Agent (tick only)

Tick only with evidence (file, commit, or test path). Every task maps to exactly one ticket under docs/tickets/v1/. Blocked items stay visibly unticked with the named blocker. Source of truth for scope: the approved PRD.

## Day 0: documentation and scaffold

- [ ] **DOCS-1** Doc set complete, grilled, approved (t-v1-docs). Covers SPEC, ARCHITECTURE, SYSTEM_DESIGN, PLANNING, ENGINEERING_DECISIONS, MUST_DO_CHECKS, this file, the ticket tree, AGENTS.md, CLAUDE.md, README, mkdocs, TRACEABILITY_MATRIX, RUNBOOK, CHANGELOG, AI_TOOLING upkeep.
- [ ] **TOOL-1** Tooling green: pyproject with lean deps, requirement groups generated, pre-commit adapted, secrets baseline generated, e2e gate customized, mkdocs configured (t-v1-tooling).
- [ ] **DOCK-1** Docker and IaC: Dockerfile, docker-compose.dev.yml, docker-compose.prod.yml, .dockerignore, nginx site, deploy and rollback scripts, CI v1 (lint, types, security, tests, docs, image build) (t-v1-docker-ci).

## Day 1: foundations and data

- [ ] **CFG-1** Config module: typed settings for every key in SPEC Section 18, no env reads elsewhere (t-v1-config).
- [ ] **DATA-1** Schema and migrations: all SPEC Section 6 tables with constraints, tenant scoping, audit append only, outbox and autovacuum parameters (t-v1-data-layer).
- [ ] **SEED-1** Seed copy, provenance note, ingestion pipeline, cleaning report with verified counts (185 raw rows, 1 exact duplicate, 1 negative total, 1 impossible date, 27 raw missing-status rows) (t-v1-seed-ingestion).
- [ ] **WEB-1** Webhook: validation, dedup with collision rejection, conversation ordering with reorder window and seq reset, identity normalization, contentless pre-screen (t-v1-webhook-intake).
- [ ] **LLM-1** LLM layer: adapters (OpenRouter primary, Gemini fallback), embeddings adapter, prompt store with versions, usage and cost recording, failure seam hooks (t-v1-llm-layer).
- [ ] **LOOK-1** Order lookup, all three register templates, ambiguity handling (t-v1-lookup-templates).
- [ ] **OBS-1** Observability: structlog JSON, OTel spans, KPI rows, masking rules (t-v1-observability).

## Day 2: actions and money

- [ ] **ACT-1** Cancel with confirmation gate, address change, handover, multi-intent and clarify paths (t-v1-actions).
- [ ] **MNY-1** Refund state machine, provider adapter with idempotency keys, outcome classification, recovery sweep, prune, ledger reconciliation (t-v1-money).
- [ ] **STF-1** Staff auth (argon2id, signed sessions, roles), approvals API and page with concurrency guard (t-v1-staff-approvals).
- [ ] **GRD-1** Guardrails: input screens, output checks, classifier fail closed (t-v1-guardrails).
- [ ] **POL-1** Policy store, resolver with effective dates, publish API, seed versions, cache invalidation hook (t-v1-policy).
- [ ] **CCH-1** Semantic cache, dedup marker, per phone rate limits, degradation paths (t-v1-cache-limits).
- [ ] **ANL-1** Audit and KPI wiring, analytics page and summary API, provenance endpoints (t-v1-analytics).

## Day 3: proof and release

- [ ] **EVL-1** Evaluation suite: 39 cases over HTTP, failure seam, report generation (t-v1-eval).
- [ ] **LOD-1** Load test: Locust scenarios with duplicates, out-of-order mix, approval race, invariant checks, report (t-v1-load).
- [ ] **REL-1** Release: CI v2 eval gate, image publish, live deploy, rollback drill (t-v1-release).
- [ ] **CMP-1** Companion deliverables: SCALING.md, CODE_REVIEW.md, TEAM_PLAN.md, CLIENT_UPDATE.md, POSTMORTEM.md (t-v1-companion).
- [ ] **RDM-1** README verified on a fresh clone under 10 minutes, demo page polish, video script (t-v1-readme-demo).

## Stretch: bonuses (gated, ED-14)

- [ ] **BON-1** Alerts increment on the analytics page (t-v1-bonus-alerts).
- [ ] **BON-2** Vision check of damaged item photo (t-v1-bonus-vision).
- [ ] **BON-3** Bangla voice message (t-v1-bonus-voice).
- [ ] **BON-4** Red team generator (t-v1-bonus-redteam).

## After delivery

- [ ] **RET-1** RETRO.md and handover notes (before repository handover).
