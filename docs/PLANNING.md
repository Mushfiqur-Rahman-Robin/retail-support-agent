# PLANNING - Retail Support Agent (v1)

| Field | Value |
|---|---|
| Version | v1.0 |
| Date | 2026-12-24 |
| Status | Active. Extends the approved PRD. |
| Window | 3 day timebox for the core, then a gated bonus stretch lane (ED-14) |

## 1. Delivery overview

The PRD is approved and locked. This plan turns it into ordered, gated work. Every task has a ticket under docs/tickets/v1/. Documentation and tests land in the same change as the code they cover. The five companion deliverables are real deliverables with their own gates, not afterthoughts.

## 2. Phase gates

| Phase | Content | Gate to pass | Status |
|---|---|---|---|
| Day 0, docs | SPEC, ARCHITECTURE, SYSTEM_DESIGN, PLANNING, ENGINEERING_DECISIONS, MUST_DO_CHECKS, TASKS with tickets, AGENTS.md and CLAUDE.md, README, mkdocs, e2e gate customization, pyproject and requirement groups, compose and Dockerfile, .env.example, secrets baseline, CI v1 | Product owner approves the doc set before any code | complete, U-19 history kept as is by owner decision on 2026-12-26 (ED-66) |
| Day 1, foundations and data | Config module, schema and migrations, seed ingestion with cleaning report, webhook with validation dedup ordering identity, LLM adapters with prompt store, order lookup, language tiers, observability records | Ingestion report matches the seed numbers, webhook contract demonstrable, integration tests green | complete on 2026-12-25 (217 collected tests, 216 passed, 1 skipped, 91.11 percent coverage, e2e gate PASS 55 FAIL 0) |
| Day 2, actions and money | Cancel with confirmation gate, address change, refund state machine with idempotency and recovery, approval page and API, guardrails, policy versioning, caching and rate limits, audit and KPI records, staff auth, analytics page | Money invariants and guardrail tests green, coverage gates met | complete on 2026-12-25, UI, provenance and policies pages refreshed on 2026-12-26 (ED-58, ED-59), dark mode and mobile polish (ED-60) |
| Day 3, proof and release | Evaluation suite and report, Locust load test and report, chaos drill, CI v2 with the eval gate blocking release, image publish, live deploy with rollback drill, companion deliverables, README verified under 10 minutes, video script | Everything in PRD Section 17 green | complete up to product owner gates: VPS live deploy and rollback drill await host, DNS and secrets. U-19 history stays as is by owner decision on 2026-12-26 (ED-66). UI v2 and local freshness pass on 2026-12-26 (ED-59), and the production interface gate, media UI, matrix green theme and local manual test sheet landed on 2026-12-26 (ED-61, ACC-1) |
| Stretch, bonuses | Alerts increment, vision, voice message, red team generator, in that order | In scope per the owner instruction of 2026-12-24, gated: only when the core is deployed, evaluated, load tested, with time left. Drop in reverse order if the timebox threatens the core | complete on 2026-12-25, alerts error semantics clarified on 2026-12-26 (ED-57) |
| After delivery | RETRO.md and handover notes | Before repository handover | pending, RET-1 remains unticked until live deployment and owner handover |

## 3. Work breakdown by day

### Day 0 (complete): documentation and scaffold

| Task | Ticket | Notes |
|---|---|---|
| Doc set complete and grilled | t-v1-docs | This phase |
| Tooling: pyproject, requirement groups, pre-commit, secrets baseline, e2e gate, mkdocs | t-v1-tooling | No application code |
| Docker and IaC: Dockerfile, compose dev and prod, nginx site, deploy and rollback scripts, CI v1 | t-v1-docker-ci | CI v1 has no eval job yet (ED-29) |

### Day 1 (complete): foundations and data

| Task | Ticket |
|---|---|
| Config module with typed settings | t-v1-config |
| Schema and migrations (all Section 6 tables) | t-v1-data-layer |
| Seed data copy, provenance, ingestion pipeline, cleaning report | t-v1-seed-ingestion |
| Webhook: validation, dedup, ordering, identity, conversation claims | t-v1-webhook-intake |
| LLM adapters, prompt store, usage recording, failure seam hooks | t-v1-llm-layer |
| Order lookup and templates | t-v1-lookup-templates |
| Observability: logs, spans, KPI rows, masking | t-v1-observability |

### Day 2 (complete): actions and money

| Task | Ticket |
|---|---|
| Cancel with confirmation gate, address change, handover | t-v1-actions |
| Refund state machine, provider adapter, idempotency, recovery, prune | t-v1-money |
| Staff auth, approvals API and page | t-v1-staff-approvals |
| Guardrails in and out | t-v1-guardrails |
| Policy store, resolver, publish API, seed versions | t-v1-policy |
| Semantic cache, dedup marker, rate limits | t-v1-cache-limits |
| Audit and KPI wiring, analytics page | t-v1-analytics |

### Day 3 (complete up to product owner gates): proof and release

| Task | Ticket |
|---|---|
| Evaluation suite (39 cases), harness, report | t-v1-eval |
| Locust scenarios, invariant checks, report | t-v1-load |
| CI v2 eval gate, live deploy, rollback drill | t-v1-release |
| SCALING.md, CODE_REVIEW.md, TEAM_PLAN.md, RELEASE_NOTES.md, POSTMORTEM.md | t-v1-companion |
| README verified on a fresh clone, demo page polish, video script | t-v1-readme-demo |
| Production interface access gate, chat media controls, matrix green theme and local manual test sheet (2026-12-26, ED-61) | t-v1-access-media-ui |
| Multimodal input combinations, combined media caps and Bangladeshi Bangla prompt v2 (2026-12-26, ED-62) | t-v1-multimodal-inputs |
| OpenRouter primary and Gemini fallback for vision and voice using existing multimodal credentials (2026-12-26, ED-63) | t-v1-media-chain |
| Gemini Transcribe 1 voice fallback and media call cost metrics (2026-12-26, ED-64) | t-v1-gemini-transcribe-costs |
| Persisted event message types and kinds plus advisory photo gate clarification (2026-12-26, ED-65) | t-v1-message-types |
| Advisory damage photo reply wording alignment and U-19 history owner decision (2026-12-26, ED-66) | t-v1-alignment-closeout |
| Hard damage photo gate for Aurora damaged item refunds per client data pack (2026-12-26, ED-67) | t-v1-photo-gate-hardening |

### Stretch: bonuses (ED-14, complete)

| Task | Ticket | Value |
|---|---|---|
| Alerts increment on the analytics page | t-v1-bonus-alerts | 2 |
| Vision check of damaged item photo | t-v1-bonus-vision | 3 |
| Bangla voice message | t-v1-bonus-voice | 3 |
| Red team generator | t-v1-bonus-redteam | 2 |

## 4. Definition of done (release)

The PRD Section 17 list, verbatim, is the release checklist. Every line needs evidence: eval report committed, load invariants green, chaos drill documented, coverage 80 overall and 85 core, all linters and scanners green, no secrets anywhere, docs build, fresh clone under 10 minutes, live URL with revision, rollback demonstrated, companion deliverables complete, AGENTS.md identical to CLAUDE.md, e2e gate green.

## 5. Risks and mitigations

Carried from the PRD Section 18 with one addition.

| Risk | Impact | Mitigation |
|---|---|---|
| Provider slowness breaks reply latency | High | Refunds fully async, reply never waits |
| Banglish detection misfires | Medium | Heuristics first, classifier second, conversation fallback, eval coverage |
| Cost cap breach | High | Small bounded calls, prompt caching, token budget, eval reports cost |
| Cross tenant leak | Critical | Scoped queries by construction, attack cases at every tier, release blocker |
| LLM output drift | Medium | Strict schemas, one repair, fail closed to templates |
| Policy cache staleness | Medium | Namespace keyed to policy version, bump invalidates |
| Single host saturation | Medium | Async intake, worker sizing, load test before delivery |
| Timebox pressure | High | Scope frozen, bonuses drop first, docs fallback priority recorded |
| Key leakage | Critical | Env only, inert placeholders, scans, history checks |
| Redelivery storms | High | Dedup, serialization, idempotent actions |
| Outbox bloat or WAL stall | Medium | Pruning, batched claims, autovacuum parameters, monitoring query, load assertion (ED-34) |
| Provider secret missing in CI | Low | Eval job skips visibly without the secret (ED-29), owner adds it before Day 3 |

## 6. Documentation duties (same change as the work)

README, CHANGELOG [Unreleased], ARCHITECTURE checklist answers, the task's ticket ticked with evidence, and any diagram the change touches. MUST_DO_CHECKS updated the moment a new standing instruction appears.

## 7. Git and delivery flow

One branch per task: type/short-description. Commits conventional. Feature branch into dev, explicit merges to main, main is sacred. Every push requires the product owner's approval for that push (U-14). CI green on the pushed SHA before any task is called done.
