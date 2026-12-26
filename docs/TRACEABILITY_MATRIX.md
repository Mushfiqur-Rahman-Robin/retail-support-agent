# Traceability Matrix (v1)

Every requirement source maps to the ticket that implements it and the verification that proves it. Statuses are honest: pending until evidence exists, partial where Day 1 delivered part and a later ticket completes the rest. Maintained from the SPEC onward, updated in the same change as the work.

## Functional requirements

| Source | Requirement | Ticket(s) | Verification | Status |
|---|---|---|---|---|
| S3 | FR-01 webhook contract | t-v1-webhook-intake | SPEC 4.1 ACs, EC-M tests, test_webhook.py | done (WEB-1) |
| S6, R1 | FR-02 dedup | t-v1-webhook-intake, t-v1-eval, t-v1-load | EC-M-01/02/14 tests, concurrent race test, EV-22, eval and load duplicate deliveries | done (WEB-1, EVL-1, LOD-1) |
| S6 | FR-03 ordering | t-v1-webhook-intake | EC-M-03/04/17/18 tests, lapse claim and late state lookup tests | done (WEB-1) |
| S5 | FR-04 identity and isolation | t-v1-webhook-intake, t-v1-staff-approvals, t-v1-eval | intake tenant and phone scoping tests, EC-I tests, staff tenant scope tests, EV-06/20/21, eval zero leaks, load scan zero leaks | done (WEB-1, STF-1, EVL-1) |
| S1 | FR-05 ingestion and report | t-v1-seed-ingestion | report counts, EC-D-01..11 cleaning tests, EC-D-08 conflict test | done (SEED-1, EC-D-12 owned by policy and actions) |
| S2, S3 | FR-06 lookup | t-v1-lookup-templates | lookup, ambiguity, quarantined template and bare order id tests | done (LOOK-1) |
| S3 | FR-07 cancel | t-v1-actions | EC-A-01..04, OQ-16 tests in tests/integration/test_actions.py | done (ACT-1) |
| S3 | FR-08 address change | t-v1-actions | EC-A-05..07, EC-A-13 tests in tests/integration/test_actions.py | done (ACT-1) |
| S3, S4 | FR-09 refund request | t-v1-money | EC-Y-01..08 in tests/integration/test_money.py | done (MNY-1) |
| S3 | FR-10 handover | t-v1-actions | EC-A-10 and multi intent tests | done (ACT-1) |
| S4, R3 | FR-11 approvals | t-v1-staff-approvals, t-v1-load | EC-Y-14..17 tests, docs/reports/load-test-report.md approval race PASS | done (STF-1, LOD-1) |
| R1, R2 | FR-12 provider integration | t-v1-money, t-v1-eval, t-v1-load | EC-Y-09..13, EV-29..31, docs/reports/chaos-drill.log PASS, load ledger scan | done (MNY-1, EVL-1, LOD-1) |
| S2 | FR-13 language mirroring | t-v1-llm-layer, t-v1-lookup-templates | EC-L tests, classifier mixed text test, localized template tests | done (Day 1) |
| S2, R4 | FR-14 policy grounding | t-v1-policy, t-v1-eval | EC-P tests, EV-13/14 | done (POL-1, EVL-1) |
| R4 | FR-15 policy versioning | t-v1-policy | EC-P-07..12, AC-15 tests, decision version assertions and tenant-scoped `/policies` page with admin publish form (ED-59) | done (POL-1, ED-59) |
| S5, U-02 | FR-16 guardrails | t-v1-guardrails, t-v1-eval | EC-S-01/02/09, EC-I-08, EV-07/19/21/27 | done (GRD-1, EVL-1) |
| S5 | FR-17 isolation enforcement | t-v1-webhook-intake, t-v1-eval, t-v1-load | intake scoped queries, eval zero leaks across 39 cases, load zero leaks | done (WEB-1, EVL-1, LOD-1) |
| S7, R7 | FR-18 failure behavior | t-v1-llm-layer, t-v1-eval, t-v1-load | fallback chain, reply budget wrapper and AC-18.3 tests, EV-32/33, load p95 inside budget | done (LLM-1, EVL-1, LOD-1, ED-46) |
| R5 | FR-19 audit | t-v1-data-layer, t-v1-observability, t-v1-analytics | decisions, append only audit, llm_usage and kpi_messages writers, provenance and decision audit APIs | done (DATA-1, OBS-1, ANL-1) |
| S8 | FR-20 evaluation | t-v1-eval | docs/reports/eval-report.md 39/39 PASS | done (EVL-1) |
| R3 | FR-21 load test | t-v1-load | docs/reports/load-test-report.md all invariants PASS | done (LOD-1) |
| ED-55 | OpenRouter fallback credential rotation | t-v1-llm-layer, t-v1-release | settings and adapter tests, CI accepts either secret | done (ED-55) |
| ED-56 | Single production .env convention | t-v1-release, t-v1-docker-ci | prod compose, deploy.sh, check-env.sh, architecture test | done (ED-56) |
| ED-61 | Production interface access gate, media UI, matrix green theme, manual test sheet | t-v1-access-media-ui | settings and gate helper unit tests, gated page integration tests, media UI markup checks, matrix green CSS sweep, local test sheet | done locally (ED-61, live deploy owner gate) |
| ED-62 | Multimodal input combinations, combined media caps, Bangladeshi Bangla prompt v2 | t-v1-multimodal-inputs | schema combination and empty rejection unit tests, voice plus text merge and collision integration test, voice plus image and three-input tests, image-only prompt test, media cap tests, prompt v2 content test, exchange policy routing test | done locally (ED-62) |
| ED-63 | OpenRouter primary and Gemini direct fallback media chain for vision and speech, soft photo gate retained | t-v1-media-chain | MockTransport and seam unit tests for OpenRouter vision and voice, credential rotation, retries, timeout and malformed-output fallback, mapping coverage, prompt content, provider readiness and composition selection. Readiness badge integration test. Minimal live OpenRouter vision probe passed, live voice provider quota reported honestly | done (ED-63) |
| ED-64 | Gemini Transcribe 1 voice fallback and media call cost accounting | t-v1-gemini-transcribe-costs | settings and pricing unit tests, dedicated Gemini Transcribe request shape and plain text parsing tests, token usage parsing tests, audio rate cost math tests, integration tests for media llm_usage rows, kpi cost and provider calls, and a minimal live Gemini Transcribe 1 adapter probe with 71 prompt and 11 completion tokens and cost 0.000171 USD | done (ED-64) |
| ED-65 | Persisted event message types and kinds with advisory photo gate clarification | t-v1-message-types | classifier unit tests for all seven combinations, integration tests for text, image, voice and mixed event rows, provenance API and page exposure, migration upgrade and downgrade plus 0004 to head backfill tests, PRD and SPEC photo wording corrected to advisory enforcement | done (ED-65) |
| ED-66 | Advisory damage photo reply wording alignment and U-19 history owner decision | t-v1-alignment-closeout | integration tests for flagship refund reply and exchange policy advisory wording, full local gate suite, U-19 tracked file scan, status docs and owner notes updated, no history rewrite performed | done (ED-66) |
| R6 | FR-22 release pipeline | t-v1-docker-ci, t-v1-release | CI v1 green run 51664158238, CI v2 eval gate and deploy workflow committed, live deploy and rollback drill owner gated | partial (live owner gate) |
| U-07 | FR-23 KPIs and tracing | t-v1-observability | tests/unit/test_observability.py, tests/integration/test_observability.py | done (OBS-1) |
| U-07 | FR-24 analytics page | t-v1-analytics | page and API tests in tests/integration/test_analytics.py, server rendered provenance page, error rate user visible semantics (ED-57, ED-58) | done (ANL-1, ED-57, ED-58) |
| R7 | FR-25 cost guard | t-v1-llm-layer, t-v1-observability, t-v1-eval, t-v1-load | per task budget test, Decimal cost and usage rows, eval cost distribution under 0.005, final provider quota fallback run USD 0.000000 average | done (LLM-1, OBS-1, EVL-1, LOD-1) |
| S4 | FR-26 staff access | t-v1-staff-approvals | EC-S-07 tests and role gates | done (STF-1) |
| ED-02 | Outbox operations | t-v1-money, t-v1-load | worker and prune tests, load outbox and WAL health PASS | done (MNY-1, LOD-1) |

## Owner mandates

| Source | Mandate | Ticket(s) | Status |
|---|---|---|---|
| U-01, U-04, U-06 | Model agnostic layer, caching, prompt versioning | t-v1-llm-layer, t-v1-observability | done (Day 1, live smoke recorded 2026-12-25) |
| U-02 | Two guardrails | t-v1-guardrails | done (GRD-1) |
| U-03 | Redis roles | t-v1-cache-limits | done (CCH-1) |
| U-05 | Bounded retries | t-v1-llm-layer, t-v1-money | LLM adapters and provider adapter bounded retries | done (LLM-1, MNY-1) |
| U-07, U-08 | Observability, idempotency (incl. deploy idempotency) | t-v1-observability, t-v1-money, t-v1-docker-ci, t-v1-release | OBS-1, outbox idempotency, deploy script and deploy workflow committed, live deploy owner gated | partial (live owner gate) |
| U-09..U-11 | Lean code, tests, requirement groups | t-v1-tooling | done (Day 0) |
| U-12 | MkDocs site | t-v1-tooling | done (Day 0) |
| U-13 | AGENTS equals CLAUDE | t-v1-docs | done (Day 0) |
| U-14 | Git flow and per push approval | standing (MUST_DO) | active |
| U-15 | e2e gate customized | t-v1-tooling | done (Day 0) |
| U-16 | IaC | t-v1-docker-ci, t-v1-release | IaC and deploy workflow present, live deploy owner gated | partial (live owner gate) |
| U-17 | Demo page | t-v1-readme-demo, t-v1-access-media-ui | operations UI v2 with light descriptive sidebar, real AI agent chat workspace with photo and voice controls, matrix green light and dark themes, protected `/access` production sign-in, verdict-first analytics with admin customer lookup, `/policies` version page, provenance page, login and approvals pages, cache-busted assets and no-store HTML (ED-58, ED-59, ED-60, ED-61), DOM safe rendering, 50 second fresh clone quickstart at 6380e3b, eval 39/39, red team 15/15, load exit 0 with all invariants PASS and mkdocs strict green | done |
| U-18 | Traceability | this file | active |
| U-19 | Publishable repository | standing | tracked files clean and gate passes. Product owner decided on 2026-12-26 to keep the one ancestral history phrase as is without a rewrite (ED-66) |
| U-20 | AI tooling disclosure | t-v1-docs, t-v1-readme-demo | updated through Day 3 implementation and the 2026-12-26 UI, credential and analytics session | done |

## Bonus backlog (ED-14, in scope)

| Bonus | Ticket | Verification | Status |
|---|---|---|---|
| BON-1 alerts increment | t-v1-bonus-alerts | typed thresholds, analytics Warning state, structured analytics.alert log lines, unit threshold crossing tests and integration page test | done (ED-51) |
| BON-2 damage photo vision check | t-v1-bonus-vision | upload reference endpoint with limits, migration 0003 media_uploads and vision action columns, VisionPort with default OpenRouter-Gemini media chain (ED-63) and optional OpenAiCompatibleVisionAdapter override, image-as-data prompt guard, action request verdict and approvals badge, seam tests | done (ED-52, ED-63) |
| BON-3 Bangla voice message | t-v1-bonus-voice | audio upload reference with format and size limits, AsrPort with default OpenRouter-Gemini media chain (ED-63), dedicated Gemini Transcribe 1 fallback with pinned pricing and cost accounting (ED-64), speech-transcribe v1 prompt for OpenRouter, optional OpenAiCompatibleAsrAdapter override, voice_ref transcript through the normal pipeline, language mirror test and fail closed provider error. Real time live voice call is explicitly out of scope (needs telephony, streaming ASR and TTS) and documented in RUNBOOK Section 8a | done (ED-53, ED-63, ED-64) |
| BON-4 red team generator | t-v1-bonus-redteam | 5 templates x 3 mutations, webhook runner and reply leak scan, docs/reports/redteam-report.md, eval report section, live 15 of 15 passed | done (ED-54) |

## Companion deliverables

| Source | Deliverable | Ticket | Status |
|---|---|---|---|
| D1 | SCALING.md | t-v1-companion | docs/SCALING.md | done |
| D2 | CODE_REVIEW.md | t-v1-companion | docs/CODE_REVIEW.md | done |
| D3 | TEAM_PLAN.md | t-v1-companion | docs/TEAM_PLAN.md | done |
| D4 | RELEASE_NOTES.md | t-v1-companion | docs/RELEASE_NOTES.md | done |
| D5 | POSTMORTEM.md | t-v1-companion | docs/POSTMORTEM.md | done |

## Release gate notes

Day 0, Day 1, Day 2 and Day 3 implementation work is complete up to the product owner gates. The committed local evidence from 2026-12-25 is the eval report (39/39, zero leaks, zero double refunds), red team report (15 of 15 generated attacks passed), load report (50 concurrent users, 3279 requests, invariants green, p95 4100 ms, p99 5600 ms), chaos drill log (kill mid refund, one ledger record after recovery), fresh-clone verification (506 passed, 1 skipped, 83.67% overall, 88% core, mkdocs strict) and the full local gate suite, plus all four bonus items (alerts, vision upload check, Bangla voice message intake and generated red team suite 15 of 15). The 2026-12-26 product owner instructed pass added the world class server rendered operations UI and provenance page (ED-58), OpenRouter fallback credential rotation (ED-55), the single production `.env` convention (ED-56), user visible error rate semantics (ED-57), updated locked docs and tickets, and a fresh local test and gate run on 2026-12-26 (pytest 525 passed, 1 skipped, 83.88% overall, 88% core, e2e gate PASS 58 FAIL 0) recorded in the tickets and CHANGELOG. The live eval and load reports were deliberately not regenerated to preserve the owner's limited fallback provider credits, and that decision is recorded honestly. CI v2 adds the evaluation gate job accepting either OpenRouter secret and the manual deploy workflow, which await the VPS, DNS and repository secrets from the product owner for live verification. Owner actions remain open and are reported honestly in `.owner-actions.local.md`: live VPS deploy and rollback drill, repository OpenRouter secret (either primary or fallback key), production `.env` values and server credentials, optional Logfire attach (OTEL_EXPORTER_OTLP_ENDPOINT and OTEL_EXPORTER_OTLP_HEADERS with a Logfire OTLP base endpoint and write token, no SDK or code change), optional dedicated OpenAI compatible media provider override keys (the default media chain reuses existing OpenRouter and Gemini keys, ED-63), walkthrough video recording, AI tooling review and the RET-1 handover retrospective. The local dev activity database was reset on 2026-12-26 through `scripts/reset_demo_activity.py` preserving 182 seed orders and 4 policy versions, and the refreshed UI was verified with Chromium screenshots and browser smoke tests. The 2026-12-26 continuation pass added the shared `/access` production interface gate, meaningful local staff identities with argon2id hashes in the untracked `.env`, chat photo and voice message controls, matrix green light and dark theme tokens, and the gitignored `.test-questions.local.md` manual test sheet (ED-61, ACC-1). Its local verification passed pytest 537 passed, 1 skipped, 84.09% overall coverage, all lint, type, security, docs and secret gates, browser smoke without provider credits, and the local end to end gate PASS 58 FAIL 0 WARN 2 SKIP 2. The same day multimodal inputs, combined media caps, Bangladeshi Bangla prompt v2 and broader support phrasing landed as ED-62 (MMI-1). Its local verification passed pytest 559 passed, 1 skipped, 84.24% overall coverage, all lint, type, security, docs and secret gates, browser smoke for image plus text, image only and voice plus text plus image, refreshed screenshots and the local end to end gate PASS 58 FAIL 0 WARN 2 SKIP 2. The same day OpenRouter primary with Gemini direct fallback landed for vision and speech (ED-63, MED-1), reusing the existing multimodal provider keys and keeping the damage photo gate advisory. Its local verification passed pytest 580 passed, 1 skipped, 84.26% overall coverage, all lint, type, security, docs and secret gates, and the local end to end gate PASS 58 FAIL 0 WARN 2 SKIP 2. One minimal live vision probe through OpenRouter succeeded with a strict JSON uncertain verdict. A minimal live voice probe hit OpenRouter HTTP 402 because audio requires at least $0.50 account balance and Gemini direct HTTP 429 provider quota, so live voice validation remains blocked on provider quota or an owner-funded balance rather than code changes. The ED-63 commits 91e09ba and dbcdadf were pushed to `origin/dev` after owner approval and CI run 51920929216 passed on dbcdadf. The 2026-12-26 follow-up pass added Gemini Transcribe 1 voice fallback with media call cost accounting (ED-64, MED-2) and persisted event message types plus advisory photo gate clarification (ED-65, MSG-1). Local verification passed pytest 592 passed, 1 skipped, 84.49% overall coverage, all lint, type, security, docs and secret gates, and the local end to end gate PASS 58 FAIL 0 WARN 2 SKIP 2, and a minimal live Gemini Transcribe 1 adapter probe returned 71 prompt and 11 completion tokens with recorded cost 0.000171 USD. The 2026-12-26 closeout pass aligned advisory damage photo reply wording and recorded the U-19 owner decision to keep existing history as is without a rewrite (ED-66, ALN-1). Its local verification passed pytest 593 passed, 1 skipped, 84.54% overall coverage, all lint, type, security, docs and secret gates, and the local end to end gate PASS 59 FAIL 0 WARN 1 SKIP 2. The ED-64, ED-65 and ED-66 commits were pushed to `origin/dev` after owner approval on 2026-12-26. Live VPS deployment, DNS, certbot, repository OpenRouter secret and dev to main release remain owner gated and tracked in `.owner-actions.local.md`.
