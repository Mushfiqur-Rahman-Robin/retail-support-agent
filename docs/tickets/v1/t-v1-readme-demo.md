# t-v1-readme-demo: README and demo polish (RDM-1)

Phase: Day 3 (complete)

## Source
- PRD: U-17 (demo page), PRD Section 17 item 9 (fresh clone under 10 minutes)
- PLANNING: Day 3

## Goal
A README that takes a fresh clone to a running full stack in under 10 minutes, a demo page worth showing, and the video script for the product owner.

## Subtickets

- [x] README verified on a fresh clone: clone, .env from example, keys, compose up, migrate, ingest, open pages, webhook curl example, tests, eval, load, mkdocs serve. Evidence: fresh clone at commit 6380e3b. Quickstart time 50 seconds. pytest 506 passed, 1 skipped with 83.67% overall and 88% core coverage. python -m src.eval.run 39/39 exit 0. python -m src.eval.redteam 15/15 exit 0. python -m load.run exit 0 with 3279 requests, p95 4100 ms, p99 5600 ms, 18.0% duplicate deliveries, 10.4% late out-of-order and all invariants PASS. mkdocs build --strict exit 0
- [x] Demo page: chat box posting to /webhook, reply rendering, action cards, confirmation quotes, language visible. Evidence: frontend/templates/index.html, frontend/static/app.js DOM safe rendering with language badge, status, duplicate, policy version, decision id and action cards, tests/integration/test_analytics.py page smoke and fresh clone live curl check (home, login, staff login, analytics and approvals pages returned HTTP 200)
- [x] World class UI refresh (2026-12-26, ED-58): Mobbin dashboard patterns research, responsive sidebar shell, unified design tokens, demo inbox with transcript and quick prompts, login split panel, approvals summary cards and responsive tables, analytics KPI strip and brand cards, error page actions, accessible labels and reduced motion, no Node toolchain and no external assets. Evidence: frontend/templates/base.html, index.html, login.html, approvals.html, analytics.html, error.html, provenance.html, frontend/static/style.css, frontend/static/app.js, node --check passed, tests/integration/test_analytics.py page, window selector and provenance page tests.
- [x] Dark mode, mobile polish and visual README (2026-12-26, ED-60): persistent light/dark theme following system preference with manual toggle in sidebar and mobile bar, professional chat page copy, mobile header and drawer polish, README frontend tour, original seed chat scenarios, light and dark screenshots and mobile screenshot committed under docs/assets/ui/. Evidence: frontend/templates/base.html, frontend/templates/index.html, frontend/static/style.css, frontend/static/app.js, README.md, docs/assets/ui/*.png, tests/integration/test_analytics.py theme and copy assertions, Google Chrome headless CDP screenshots and theme toggle smoke.
- [x] UI v2 clarity and completeness after owner review (2026-12-26, ED-59): light sidebar with descriptive navigation, real chat workspace with agent identity, welcome message, suggestion prompts, Enter to send, customer panel and response panel, verdict-first analytics with formatted numbers and admin customer lookup, new `/policies` version page with admin publish form, cache-busting asset fingerprint and no-store HTML headers, local demo activity reset helper preserving seed data. Evidence: frontend/templates, style.css, app.js, src/api/page_routes.py, src/api/main.py, src/policies/service.py, scripts/reset_demo_activity.py, docs/RUNBOOK.md Section 6a, tests/integration/test_policy.py::TestPolicyApi::test_policy_page_is_role_gated_and_scoped, tests/integration/test_analytics.py::TestAnalyticsPage, Chromium screenshots of demo, approvals, analytics and policies pages on 2026-12-26, node --check, bash reset on local dev database preserving 182 orders and 4 policy versions.
- [x] Video script outline: system walkthrough plus one failure case (crash recovery or injection refusal). Evidence: docs/VIDEO_SCRIPT.md covers lookup, isolation, safety, staff approval, analytics, chaos drill failure case and close
- [x] AI_TOOLING.md updated with the implementation phase rows (U-20). Evidence: docs/AI_TOOLING.md includes Day 2 and Day 3 rows, reply budget correction, load and chaos live findings

## Out of scope
- The video recording itself (product owner).

## Edge cases
- README must not assume pre-existing knowledge, every command copyable.

## Verification
- [x] Timed fresh-clone run under 10 minutes. Evidence: clone, env from .env.example, uv sync --extra dev, docker compose up -d --build, health, home/login pages, webhook curl, staff login and analytics/approvals pages completed in 50 seconds on 2026-12-25
- [x] Demo page usable with the seed events. Evidence: fresh clone webhook e01 ORD-2001 returned status processed, language banglish, one action and a reply. Home and staff pages returned HTTP 200

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] The timed run recorded in the PR. Evidence: 50 second quickstart timing and full fresh-clone verification command results recorded in this ticket and the final handover report
