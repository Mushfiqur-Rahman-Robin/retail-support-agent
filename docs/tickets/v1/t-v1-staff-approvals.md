# t-v1-staff-approvals: Staff auth and approvals (STF-1)

Phase: Day 2 (pending)

## Source
- PRD: FR-11, FR-26, ED-25, EC-Y-14 to EC-Y-17, EC-I-09, EC-I-10, EC-S-07
- SPEC: Sections 4.11, 4.25, 7

## Goal
Staff authentication from configuration with argon2id and signed sessions, the approvals API and page with a concurrency-safe decision guard, and role checks on every staff endpoint.

## Subtickets

- [ ] STAFF_USERS_JSON parsing (username, role, active, argon2id hash), login verify, HMAC session token (cookie HttpOnly SameSite=Lax + bearer), TTL from config, logout.
- [ ] Login rate limiting and audit of logins.
- [ ] Approvals listing with pending age, approve and reject with optional note, audited.
- [ ] Concurrency guard: request_version optimistic check, one winner, loser gets conflict_stale with current state (EC-Y-14, EC-Y-15, EC-C-05).
- [ ] Guards on invalid transitions: approve processed (EC-Y-16), reject paid (EC-Y-17).
- [ ] Role checks per endpoint (viewer, approver, admin), 401 without session, 403 on insufficient role (EC-S-07).
- [ ] In-scope 404 semantics for foreign ids plus audited attempt (EC-I-10).
- [ ] Approvals page (Jinja2) with the queue, pending age, actions, provenance links.
- [ ] Staff provisioning runbook command for generating argon2 hashes (ED-25).
- [ ] Tests: login success and failure, rate limit, role gates, concurrency race, invalid transitions, foreign id scope, EC-S-07.

## Out of scope
- Policy publish endpoint (t-v1-policy). Analytics (t-v1-analytics).

## Edge cases
- Two approvers clicking at once under load: covered again by the load test race task.

## Verification
- [ ] pytest green with the named tests.
- [ ] Page flow: login, list, approve, provenance visible.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Exactly one decision wins under concurrent approvals
