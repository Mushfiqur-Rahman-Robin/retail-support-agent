# t-v1-access-media-ui: production interface access gate, media UI and matrix green polish (ACC-1)

Phase: Day 3 (owner polish, complete locally)

## Source
- Owner instruction 2026-12-26 (continuing the prior working session): protect the production interface with a shared password sign-in (configured shared username plus a random 64 hex password), update staff credentials with meaningful names in `.env`, expose voice and image capabilities in the UI, switch the UI accent to matrix green, keep a gitignored manual test question sheet, keep docs and tests fresh and keep owner actions current.
- SPEC Section 7, Section 18, FR-26, ED-61, ED-52, ED-53, ED-58, ED-59, ED-60 and U-17.

## Goal
The deployed HTML interface is protected from random visitors while the machine interfaces stay compatible, the chat workspace exposes the implemented photo and Bangla voice bonus paths, the UI uses a matrix green theme, local staff identities are meaningful, and the owner can test the system with an accurate gitignored question sheet.

## Subtickets

- [x] Typed shared interface gate settings `SITE_ACCESS_USERNAME` and `SITE_ACCESS_PASSWORD` with together-pair and minimum password length validation, production startup requirement, property `site_access_enabled` and inert `.env.example` placeholders. Evidence: src/config/settings.py, .env.example, tests/unit/test_config.py::TestProductionHardening and TestSiteAccessGateSettings.
- [x] Gate implementation: signed cookie derived from `STAFF_SESSION_SECRET`, `/access` standalone page, `POST` and `DELETE /api/v1/site/session`, constant time credential comparison, login rate limiting, safe local `next` paths, HTML page redirects with HTTP 303 while `/health`, `/version`, `/webhook`, `/static/*` and `/api/*` keep their documented boundaries. Evidence: src/api/site_gate.py, src/api/main.py, src/api/page_routes.py, frontend/templates/access.html, tests/unit/test_site_gate.py, tests/integration/test_site_access.py.
- [x] Meaningful local staff identities provisioned as argon2id hashes in the untracked `.env` (`tanvir_admin`, `nadia_viewer`, `amina_approver`, `rafiq_approver`) with existing harness password keys aligned and no committed or logged plaintext values. Evidence: `.env` (gitignored), docs/RUNBOOK.md Section 6, docs/ENGINEERING_DECISIONS.md ED-61.
- [x] Chat workspace media UI: Attach photo, Upload voice and Record voice controls, local previews, client byte limits, `/api/v1/media/images` and `/api/v1/media/audio` upload flow, `image_ref` with text and `voice_ref` without text, result badges/rows, provider readiness badges and clear fail-closed error handling. Evidence: frontend/templates/index.html, frontend/static/app.js, frontend/static/style.css, src/api/page_routes.py, tests/integration/test_site_access.py.
- [x] Matrix green UI accent theme for light and dark modes replacing purple tokens, including buttons, focus rings, active navigation, chat bubbles, avatars, meters, vision badges and `/access`. Evidence: frontend/static/style.css, tests/integration/test_site_access.py.
- [x] Gitignored manual test question sheet with seed, policy, action, language, safety, media, UI and webhook cases plus expected outcomes. Evidence: `.test-questions.local.md` (gitignored via `.gitignore`).
- [x] Documentation and ticket refresh: ED-61, PRD surfaces and FR-26 note, SPEC API pages and configuration table, ARCHITECTURE overview and deployment view, RUNBOOK local/production/staff/media sections, README frontend tour, quick start, configuration and media scope, CHANGELOG Unreleased, TASKS, coverage map, TRACEABILITY_MATRIX, MUST_DO_CHECKS lessons, AI_TOOLING, VIDEO_SCRIPT and owner actions. Evidence: docs/ENGINEERING_DECISIONS.md, docs/PRD.md, docs/SPEC.md, docs/ARCHITECTURE.md, docs/RUNBOOK.md, README.md, docs/CHANGELOG.md, docs/TASKS.md, docs/tickets/v1/README.md, docs/TRACEABILITY_MATRIX.md, docs/MUST_DO_CHECKS.md, docs/AI_TOOLING.md, docs/VIDEO_SCRIPT.md, `.owner-actions.local.md`.

## Out of scope
- Live VPS deployment, DNS changes, certbot execution and main merge (owner gates in t-v1-release). Dev push was completed on 2026-12-26.
- Real time telephone voice calling (still out of scope, ED-53).

## Edge cases
- Gate disabled when both keys empty in local dev and tests. Partial pair or short password fails fast.
- Open redirect attempts through `next` fall back to `/`. `/access` loops back to `/` after successful sign-in.
- Voice note combines with typed text and can accompany a photo. Image upload can accompany text or a voice note, and photo-only messages get a clarifying prompt (updated by ED-62).
- When both configured media providers are unavailable, the UI shows a clear error or `unavailable` verdict and never creates an unsafe action. The readiness badges reflect the selected media provider credentials (ED-63).

## Verification
- [x] Unit and integration tests cover settings defaults and validation, token round trip, expiry, tamper, open redirect blocking, public path bypass, 303 page gating, login/logout cookie flow, media UI markup present and no purple CSS token. Evidence: tests/unit/test_site_gate.py, tests/unit/test_config.py, tests/integration/test_site_access.py.
- [x] Local quality gates pass on the final tree. Evidence: pytest 537 passed, 1 skipped, 84.09% overall coverage, ruff, format, mypy, pyright, bandit, vulture, pip-audit, mkdocs strict, detect-secrets, node --check and `./e2e_implementation_verification.sh` PASS 58 FAIL 0 WARN 2 SKIP 2 on 2026-12-26, recorded in docs/CHANGELOG.md and TRACEABILITY_MATRIX.md.
- [x] Browser verification of the gated UI, matrix green theme, media controls and mobile layout. Evidence: Google Chrome headless smoke passed `/access` form login, photo attach (`image_ref` payload), voice attach (`voice_ref` without text), theme toggle persistence, new conversation reset and mobile drawer open/Escape close. Refreshed screenshots were committed under `docs/assets/ui/` including `access-light.png`. No provider credits were spent (webhook and upload calls stubbed in browser only for screenshot and payload smoke).

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Tests and docs updated in the same change
- [x] Owner actions file updated with every remaining deployment step and credential location (key names only, no values)
