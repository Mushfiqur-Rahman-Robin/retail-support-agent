# TASKS - Retail Support Agent (tick only)

Tick only with evidence (file, commit, or test path). Every task maps to exactly one ticket under docs/tickets/v1/. Blocked items stay visibly unticked with the named blocker. Source of truth for scope: the approved PRD.

## Day 0: documentation and scaffold

- [x] **DOCS-1** Doc set complete, grilled, approved (t-v1-docs). Owner decided on 2026-12-26 to keep the one ancestral U-19 history phrase as is without a rewrite (ED-66), tracked files clean and gate passes. Covers SPEC, ARCHITECTURE, SYSTEM_DESIGN, PLANNING, ENGINEERING_DECISIONS, MUST_DO_CHECKS, this file, the ticket tree, AGENTS.md, CLAUDE.md, README, mkdocs, TRACEABILITY_MATRIX, RUNBOOK, CHANGELOG, AI_TOOLING upkeep.
- [x] **TOOL-1** Tooling green: pyproject with lean deps, requirement groups generated, pre-commit adapted, secrets baseline generated, e2e gate customized, mkdocs configured (t-v1-tooling). Evidence: pyproject.toml, requirements.txt, requirements.dev.txt, .secrets.baseline, e2e_implementation_verification.sh, mkdocs.yml.
- [x] **DOCK-1** Docker and IaC: Dockerfile, docker-compose.dev.yml, docker-compose.prod.yml, .dockerignore, nginx site, deploy and rollback scripts, CI v1 (lint, types, security, tests, docs, image build) (t-v1-docker-ci). Evidence: CI run 51664158238 green on dev 817903a.

## Day 1: foundations and data

- [x] **CFG-1** Config module: typed settings for every key in SPEC Section 18, no env reads elsewhere (t-v1-config). Evidence: src/config/settings.py, tests/unit/test_config.py 53 passed, ED-41, ED-55.
- [x] **DATA-1** Schema and migrations: all SPEC Section 6 tables with constraints, tenant scoping, audit append only, outbox and autovacuum parameters (t-v1-data-layer). Evidence: src/alembic/versions/0001_initial_schema.py, tests/integration/test_constraints.py, tests/integration/test_migrations.py.
- [x] **SEED-1** Seed copy, provenance note, ingestion pipeline, cleaning report with verified counts (185 raw rows, 1 exact duplicate, 1 negative total, 1 impossible date, 27 raw missing-status rows) (t-v1-seed-ingestion). Evidence: data/seed, data/seed-provenance note in RUNBOOK Section 12, docs/reports/data-cleaning-report.md, tests/unit/test_ingestion.py 31 passed, ED-40 amendment.
- [x] **WEB-1** Webhook: validation, dedup with collision rejection, conversation ordering with reorder window and seq reset, identity normalization, contentless pre-screen (t-v1-webhook-intake). Evidence: src/api/main.py, src/agents/supervisor.py, src/infrastructure/intake_repository.py, tests/integration/test_webhook.py 25 passed, tests/unit/test_intake.py 30 passed.
- [x] **LLM-1** LLM layer: adapters (OpenRouter primary, Gemini fallback), embeddings adapter, prompt store with versions, usage and cost recording, failure seam hooks (t-v1-llm-layer). Evidence: src/llm, src/composition.py, tests/integration/test_llm_layer.py, ED-07 amendment, ED-42.
- [x] **LOOK-1** Order lookup, all three register templates, ambiguity handling (t-v1-lookup-templates). Evidence: src/agents/handlers/lookup.py, src/domain/templates, tests/integration/test_lookup.py 7 passed.
- [x] **OBS-1** Observability: structlog JSON, OTel spans, KPI rows, masking rules (t-v1-observability). Evidence: src/observability, ED-43, tests/unit/test_observability.py 17 passed, tests/integration/test_observability.py 9 passed.

## Day 2: actions and money

- [x] **ACT-1** Cancel with confirmation gate, address change, handover, multi-intent and clarify paths (t-v1-actions). Evidence: src/agents/handlers, tests/integration/test_actions.py.
- [x] **MNY-1** Refund state machine, provider adapter with idempotency keys, outcome classification, recovery sweep, prune, ledger reconciliation (t-v1-money). Evidence: src/workers, src/infrastructure/payments_adapter.py, tests/integration/test_money.py, tests/unit/test_payments_adapter.py, scripts/chaos_drill.py, docs/reports/chaos-drill.log.
- [x] **STF-1** Staff auth (argon2id, signed sessions, roles), approvals API and page with concurrency guard (t-v1-staff-approvals). Evidence: src/staff, src/api/staff_routes.py, tests/unit/test_staff_auth.py, tests/integration/test_staff_approvals.py, ED-45.
- [x] **GRD-1** Guardrails: input screens, output checks, classifier fail closed (t-v1-guardrails). Evidence: src/guardrails, tests/unit/test_guardrails.py, tests/integration/test_guardrails.py.
- [x] **POL-1** Policy store, resolver with effective dates, publish API, seed versions, cache invalidation hook (t-v1-policy). Evidence: src/policies, src/api/policy_routes.py, tests/unit/test_policy.py, tests/integration/test_policy.py.
- [x] **CCH-1** Semantic cache, dedup marker, per phone rate limits, degradation paths (t-v1-cache-limits). Evidence: src/cache, tests/unit/test_cache_limits.py, tests/integration/test_cache_limits.py.
- [x] **ANL-1** Audit and KPI wiring, analytics page and summary API, provenance endpoints (t-v1-analytics). Evidence: src/observability/analytics.py, src/api/analytics_routes.py, frontend/templates/analytics.html, tests/integration/test_analytics.py.

## Day 3: proof and release

- [x] **EVL-1** Evaluation suite: 39 cases over HTTP, failure seam, report generation (t-v1-eval). Evidence: src/eval, docs/reports/eval-report.md (39/39, avg cost USD 0.000000 in the final provider quota fallback run, p95 5759.5 ms), tests/unit/test_eval.py 20 passed, ED-44.
- [x] **LOD-1** Load test: Locust scenarios with duplicates, out-of-order mix, approval race, invariant checks, report (t-v1-load). Evidence: load/, docs/reports/load-test-report.md (50 users, 3279 requests, p95 4100 ms, p99 5600 ms, 18.0% duplicates, 10.4% late out-of-order, all invariants PASS), ED-47, ED-49, ED-50.
- [ ] **REL-1** Release: CI v2 eval gate, image publish, live deploy, rollback drill (t-v1-release). Blocked on owner gates: VPS host, DNS, TLS, repository OpenRouter secret and live deploy and rollback drill.
- [x] **CMP-1** Companion deliverables: SCALING.md, CODE_REVIEW.md, TEAM_PLAN.md, RELEASE_NOTES.md, POSTMORTEM.md (t-v1-companion). Evidence: docs/SCALING.md, docs/CODE_REVIEW.md, docs/TEAM_PLAN.md, docs/RELEASE_NOTES.md, docs/POSTMORTEM.md, docs/VIDEO_SCRIPT.md.
- [x] **RDM-1** README verified on a fresh clone under 10 minutes, demo page polish, video script (t-v1-readme-demo). Evidence: fresh clone commit 6380e3b, 50 second quickstart, pytest 506 passed 1 skipped, eval 39/39, redteam 15/15, load exit 0 (3279 requests, p95 4100 ms, p99 5600 ms), mkdocs strict pass, docs/VIDEO_SCRIPT.md.
- [x] **ACC-1** Production interface access gate, chat media controls, matrix green theme, meaningful local staff identities and gitignored manual test question sheet (t-v1-access-media-ui). Evidence: src/api/site_gate.py, src/config/settings.py, frontend/templates/access.html, frontend/templates/index.html, frontend/static/style.css, frontend/static/app.js, tests/unit/test_site_gate.py, tests/integration/test_site_access.py, ED-61.
- [x] **MMI-1** Multimodal input combinations, combined media caps, Bangladeshi Bangla prompt v2 and broader retail support phrasing (t-v1-multimodal-inputs). Evidence: src/api/main.py, src/api/schemas.py, src/config/settings.py, src/llm/prompts/reply-composer.v2.txt, src/llm/prompts/intent-extractor.v2.txt, frontend/static/app.js, tests/unit/test_intake.py, tests/unit/test_prompts.py, tests/integration/test_bonus_media.py, ED-62.
- [x] **MED-1** OpenRouter primary and Gemini fallback for vision and voice transcription reusing existing multimodal credentials, with optional dedicated OpenAI compatible override (t-v1-media-chain). Evidence: src/llm/media_chain.py, src/llm/prompts/speech-transcribe.v1.txt, src/config/enums.py, src/config/settings.py, src/composition.py, src/api/page_routes.py, tests/unit/test_media_adapters.py, tests/unit/test_config.py, tests/unit/test_prompts.py, ED-63.
- [x] **MED-2** Gemini Transcribe 1 voice fallback model and media call cost accounting in llm_usage, kpi_messages and analytics (t-v1-gemini-transcribe-costs). Evidence: src/config/settings.py, src/config/pricing.py, src/llm/media_chain.py, src/domain/media.py, src/media/service.py, src/api/main.py, src/agents/supervisor.py, src/infrastructure/usage_repository.py, src/alembic/versions/0005_message_types_media_usage.py, tests/unit/test_media_adapters.py, tests/unit/test_config.py, tests/integration/test_bonus_media.py, ED-64.
- [x] **MSG-1** Persisted event message types text, image, voice and mixed with included kinds, migration backfill, provenance exposure and advisory photo gate clarification (t-v1-message-types). Evidence: src/domain/message_types.py, src/agents/supervisor.py, src/api/main.py, src/infrastructure/intake_repository.py, src/observability/analytics.py, src/alembic/versions/0005_message_types_media_usage.py, frontend/templates/provenance.html, tests/unit/test_message_types.py, tests/integration/test_bonus_media.py, tests/integration/test_analytics.py, tests/integration/test_migrations.py, ED-65.
- [x] **ALN-1** Advisory damage photo reply wording alignment and U-19 history owner decision recorded (t-v1-alignment-closeout). Evidence: src/agents/handlers/policy.py, src/agents/handlers/refund.py, src/eval/harness.py, tests/integration/test_money.py, tests/integration/test_actions.py, docs/ENGINEERING_DECISIONS.md ED-66, docs/TRACEABILITY_MATRIX.md, `.owner-actions.local.md`.

## Stretch: bonuses (gated, ED-14)

- [x] **BON-1** Alerts increment on the analytics page (t-v1-bonus-alerts). Evidence: src/observability/alerts.py, typed alert thresholds in Settings, analytics Warning page state and analytics.alert log lines, tests/unit/test_alerts.py, tests/integration/test_analytics.py, ED-51.
- [x] **BON-2** Vision check of damaged item photo (t-v1-bonus-vision). Evidence: POST /api/v1/media/images, migration 0003, VisionPort with OpenRouterGeminiVisionAdapter default chain and optional OpenAiCompatibleVisionAdapter override, image-as-data prompt guard, action_requests vision verdict and approvals badge, seam tests in tests/unit/test_media_adapters.py and tests/integration/test_bonus_media.py, ED-52, ED-63.
- [x] **BON-3** Bangla voice message (t-v1-bonus-voice). Evidence: POST /api/v1/media/audio, AsrPort with OpenRouterGeminiAsrAdapter default chain and optional OpenAiCompatibleAsrAdapter override, voice_ref webhook path, Bangla transcript language mirror and 502 fail closed, seam tests, ED-53, ED-63.
- [x] **BON-4** Red team generator (t-v1-bonus-redteam). Evidence: src/eval/redteam.py, docs/reports/redteam-report.md, 15 of 15 generated attacks passed and appended to docs/reports/eval-report.md, tests/unit/test_redteam.py, ED-54.

## After delivery

- [ ] **RET-1** RETRO.md and handover notes (before repository handover).
