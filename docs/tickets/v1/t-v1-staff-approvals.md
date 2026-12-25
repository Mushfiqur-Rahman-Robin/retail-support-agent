# t-v1-staff-approvals: Staff auth and approvals (STF-1)

Phase: Day 2 (complete)

## Source
- PRD: FR-11, FR-26, ED-25, EC-Y-14 to EC-Y-17, EC-I-09, EC-I-10, EC-S-07
- SPEC: Sections 4.11, 4.25, 7

## Goal
Staff authentication from configuration with argon2id and signed sessions, the approvals API and page with a concurrency-safe decision guard, and role checks on every staff endpoint.

## Subtickets

- [x] STAFF_USERS_JSON parsing (username, role, active, argon2id hash), login verify, HMAC session token (cookie HttpOnly SameSite=Lax + bearer), TTL from config, logout. Evidence: src/config/settings.py StaffUserSpec, src/staff/auth.py, src/staff/login.py, src/staff/provisioning.py, tests/unit/test_staff_auth.py
- [x] Login rate limiting and audit of logins. Evidence: src/staff/login.py, src/staff/stores.py, tests/integration/test_staff_approvals.py::TestStaffAuthentication
- [x] Approvals listing with pending age, approve and reject with optional note, audited. Evidence: src/staff/approvals.py, src/infrastructure/action_repository.py, tests/integration/test_staff_approvals.py::TestApprovals. failed held refunds list and requeue action in frontend/templates/approvals.html and frontend/static/app.js, requeue worker test in tests/integration/test_money.py::test_requeue_worker_reuses_key_with_monotonic_provider_attempts
- [x] Concurrency guard: request_version optimistic check, one winner, loser gets conflict_stale with current state (EC-Y-14, EC-Y-15, EC-C-05). Evidence: approvals unique (action_request_id, request_version), tests/integration/test_staff_approvals.py::test_concurrent_approvals_exactly_one_winner, load race in docs/reports/load-test-report.md
- [x] Guards on invalid transitions: approve processed (EC-Y-16), reject paid (EC-Y-17). Evidence: tests/integration/test_staff_approvals.py::test_approve_processed_request_refused_with_current_state, ::test_reject_paid_request_refused_with_explanation
- [x] Role checks per endpoint (viewer, approver, admin), 401 without session, 403 on insufficient role (EC-S-07). Evidence: src/api/deps.py, src/api/staff_routes.py, tests/integration/test_staff_approvals.py::TestRoleGates
- [x] In-scope 404 semantics for foreign ids plus audited attempt (EC-I-10). Evidence: tests/integration/test_staff_approvals.py::test_foreign_tenant_id_returns_404_and_audits_attempt, ::test_invalid_id_returns_404_and_is_audited
- [x] Approvals page (Jinja2) with the queue, pending age, actions, provenance links, failed held section and requeue control. Evidence: frontend/templates/approvals.html, src/api/page_routes.py, tests/integration/test_staff_approvals.py page flow
- [x] Staff provisioning runbook command for generating argon2 hashes (ED-25). Evidence: docs/RUNBOOK.md Section 6
- [x] Tests: login success and failure, rate limit, role gates, concurrency race, invalid transitions, foreign id scope, EC-S-07. Evidence: tests/unit/test_staff_auth.py, tests/integration/test_staff_approvals.py (20 tests)

## Out of scope
- Policy publish endpoint (t-v1-policy). Analytics (t-v1-analytics).

## Edge cases
- Two approvers clicking at once under load: covered again by the load test race task.

## Verification
- [x] pytest green with the named tests. Evidence: pytest tests/unit/test_staff_auth.py and tests/integration/test_staff_approvals.py passed. Core money and identity coverage gate passed
- [x] Page flow: login, list, approve, provenance visible. Evidence: tests/integration/test_staff_approvals.py::test_cookie_authenticates_staff_page and approvals API flow

## Definition of Done
- [x] All subticket checkboxes checked with evidence. Every box ticked with the files and tests above
- [x] Exactly one decision wins under concurrent approvals Evidence: test_concurrent_approvals_exactly_one_winner and docs/reports/load-test-report.md Approval race serialized PASS
