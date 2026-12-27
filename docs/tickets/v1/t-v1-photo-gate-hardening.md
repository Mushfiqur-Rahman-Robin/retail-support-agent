# t-v1-photo-gate-hardening: hard damage photo gate for Aurora damaged item refunds (PHG-1)

Phase: Day 3 (owner alignment, complete locally)

## Source
- client data pack `policies/aurora.md`: `Damaged items: full refund or exchange. Photo required.`
- client data pack bonus task: `Check a photo of a damaged item with a vision model before a refund goes to approval`.
- Product owner instruction 2026-12-26: align PRD, code, docs and tests with the client data pack and make everything work.
- PRD FR-09, FR-11, FR-19. SPEC 4.9, Section 6, Section 7, Section 8, Section 12.3, Section 16. ED-06, ED-52, ED-53, ED-63, ED-65, ED-66, ED-67.

## Goal
Enforce the client data pack Aurora policy as a hard damage photo gate. Damage photo required and a damaged vision verdict before a refund request is accepted or staff approval is allowed, with safe fail-closed replies, clear audit records and aligned docs and tests.

## Subtickets

- [x] Hard refund intake gate for Aurora damaged item claims: missing photo returns localized `photo-required` with no action row, `not_damaged` returns `photo-not-damaged`, `uncertain` and `unavailable` return localized clarification, and only `damaged` creates the request. Evidence: src/agents/handlers/refund.py, src/domain/templates/*/photo-*.txt, src/domain/templates.py, audit actions `refund_photo_required` and `refund_photo_blocked`.
- [x] Persist the requirement explicitly with additive migration 0006 adding `is_photo_required boolean NOT NULL DEFAULT false` to `action_requests`, selected by repository records, queue items and provenance. Evidence: src/alembic/versions/0006_photo_required_gate.py, src/infrastructure/action_repository.py, src/observability/analytics.py, tests/integration/test_migrations.py.
- [x] Staff approval hard gate: `is_photo_required` requests need an image reference and a damaged vision verdict, otherwise HTTP 409 `conflict_photo_required` with audit `approval_attempt_photo_required` and no outbox row. Reject remains allowed. The automatic confirmation path rechecks the same gate before auto approval, clears the pending quote when a follow-up photo invalidates the verdict, and the gate follows the resolved policy fact for any brand. A repeated refund request after a blocked missing-photo claim reminds the customer that the photo is required instead of returning an unrelated eligibility refusal. Evidence: src/staff/approvals.py, src/api/staff_routes.py, src/api/errors.py, src/agents/supervisor.py, src/agents/handlers/refund.py, src/domain/media.py, src/infrastructure/audit_repository.py, tests/integration/test_staff_approvals.py, tests/integration/test_money.py::TestRefundRequestFlow::test_auto_refund_confirmation_rechecks_photo_verdict, tests/integration/test_money.py::TestRefundRequestFlow::test_published_policy_photo_requirement_is_enforced_without_redeploy, tests/integration/test_money.py::TestRefundRequestFlow::test_repeat_refund_after_blocked_photo_reminds_photo_required.
- [x] No-photo follow-up handling: after a required-photo block, a customer saying they have no photo gets a localized acknowledgement that the damage photo is required and a handover with reason `photo_required_no_photo` instead of the generic clarify question. Evidence: src/agents/handlers/refund.py, src/agents/handlers/handover.py, src/agents/supervisor.py, src/domain/templates/*/photo-cannot-provide.txt, tests/integration/test_money.py::TestRefundRequestFlow::test_customer_without_photo_is_acknowledged_and_handed_over.
- [x] Approvals page marks photo required as check needed or verified, disables Approve until verified, and maps `conflict_photo_required` to a clear message. Provenance shows the photo requirement. Chat copy states the required photo rule. Evidence: frontend/templates/approvals.html, frontend/templates/provenance.html, frontend/templates/index.html, frontend/static/app.js.
- [x] Exchange policy replies state the damage photo is required and refund replies note the checked photo is on file in English, Banglish and Bangla. Evidence: src/agents/handlers/policy.py, src/agents/handlers/refund.py, tests/integration/test_actions.py, tests/integration/test_money.py.
- [x] Evaluation harness and fixtures updated: EV-01 tests missing photo blocked then photo follow-up accepted with damaged verdict, Aurora damage refund cases upload a tiny synthetic photo with the vision seam, and uploaded media references are cleaned. Load auto refund fixtures use a non damaged return window wording so load does not depend on a live vision provider. Evidence: src/eval/harness.py, src/eval/fixtures.py, load/locustfile.py, tests/unit/test_eval.py. The harness clears the seed phone rate bucket before EV-12 so the extra photo upload step stays inside the per-phone burst limit.
- [x] PRD, SPEC, ARCHITECTURE, RUNBOOK, README, ED-67, PLANNING, TASKS, tickets, TRACEABILITY_MATRIX, AI_TOOLING, MUST_DO_CHECKS, CHANGELOG, index, AGENTS and CLAUDE, `.test-questions.local.md` and `.owner-actions.local.md` aligned with the hard gate and the client data pack. Seed policy file remains byte identical. Evidence: docs/PRD.md, docs/SPEC.md, docs/ARCHITECTURE.md, docs/RUNBOOK.md, README.md, docs/ENGINEERING_DECISIONS.md ED-67, docs/MUST_DO_CHECKS.md Section 6j, docs/TRACEABILITY_MATRIX.md, docs/AI_TOOLING.md, docs/CHANGELOG.md, AGENTS.md, CLAUDE.md, `.test-questions.local.md`, `.owner-actions.local.md`.

## Out of scope
- Exchange action execution, partial refunds, modifying the byte identical client data pack or seed policy files, spending provider credits, history rewrite and live deployment.

## Edge cases
- Missing photo, not_damaged, uncertain and unavailable verdicts all create no action request and reply in the customer language with next steps.
- Aurora non damaged return window refunds do not require a photo and set `is_photo_required` false.
- A verified damaged photo creates the request with `is_photo_required` true before the existing confirmation or staff approval threshold gate.
- Staff can reject a photo required request without a photo but cannot approve it until the damage verdict and image reference are present.
- Legacy rows created before migration 0006 default `is_photo_required` to false during expand then contract rollout.
- The automatic confirmation path blocks auto approval if a later follow-up photo changes the verdict away from damaged and clears the pending quote until a damaged verdict returns.
- After a blocked missing-photo claim, a repeated refund request for the same order returns the photo-required reminder instead of an unrelated eligibility refusal. The lookup is scoped by tenant, phone and order id.
- When the customer says they have no photo after a blocked missing-photo claim, the reply states the photo requirement and hands over to support instead of asking for the order number again.
- Evaluation uploads are cleaned by reference and load refund fixtures avoid the vision provider path.

## Verification
- [x] Integration tests cover missing photo blocked and photo follow-up accepted, all three unconfirmed verdicts blocked with audit rows, non damaged return window without photo, staff approval blocked for missing or unconfirmed photo, approval succeeds with verified photo, reject allowed, queue page badge and disabled approve, provenance field, and migration upgrade and downgrade. Evidence: tests/integration/test_money.py, tests/integration/test_bonus_media.py, tests/integration/test_staff_approvals.py, tests/integration/test_analytics.py, tests/integration/test_migrations.py.
- [x] Full local verification on 2026-12-26 after the audit fixes: pytest 610 passed, 1 skipped, 84.21% overall coverage, ruff, format, mypy, pyright, bandit, vulture, pip-audit, mkdocs strict, detect-secrets and node --check green, and `./e2e_implementation_verification.sh` PASS 59 FAIL 0 WARN 1 SKIP 2.
- [x] Local dev stack rebuilt on the updated code and reports healthy database and redis, migration 0006 applied. CI run 51969906011 passed on 406a7bf including the live 39 case evaluation gate. Committed eval and load reports remain prior-tree evidence because live report regeneration was not run locally to preserve provider credits.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Tests and docs updated in the same change
- [x] Owner actions file updated
- [x] Final quality gates green with evidence recorded
