# t-v1-policy: Policy store and resolver (POL-1)

Phase: Day 2 (complete)

## Source
- PRD: FR-15, FR-14, R4, ED-09, ED-10, EC-P
- SPEC: Section 11

## Goal
Policy versioning without redeploy: immutable versions with effective dates, a resolver with deterministic tie breaks, structured fact extraction, publish API with validation, and cache invalidation on publish.

## Subtickets

- [x] Publish endpoint (admin): content validation, effective_from validation, immutable insert, audit, future dates allowed (EC-P-08, EC-P-09), tenant-scoped staff may publish only their own brand and foreign tenant attempts audit and return in-scope 404. Evidence: src/api/policy_routes.py, src/policies/service.py, src/infrastructure/policy_repository.py, tests/integration/test_policy.py::TestPolicyApi
- [x] Resolver: newest effective_from <= decision time, tie break created_at then id (EC-P-11), in-flight decisions pinned (EC-P-12). Evidence: src/infrastructure/policy_repository.py, src/policies/service.py, tests/integration/test_policy.py::TestPolicyResolution
- [x] Structured metadata extraction at publish: window days per category, damage hours, cancellation and address conditions, delivery estimates. Evidence: src/policies/facts.py, tests/unit/test_policy.py::TestPolicyParser
- [x] Aurora notice semantics: sale item 3 days, others 10 days, sarees sale items in December (EV-13, EV-14). Evidence: src/policies/facts.py, tests/unit/test_policy.py, tests/integration/test_actions.py::TestPolicyQuestionsAndCache
- [x] Seed versions loaded by the ingestion task (SEED-1 dependency). Evidence: src/cli/ingest.py, src/domain/ingestion.py, tests/integration/test_lookup.py policy resolution
- [x] Cache namespace invalidation hook on publish (ED-32, EC-C-07). Evidence: src/api/policy_routes.py, tests/integration/test_policy.py::test_publish_invokes_cache_invalidation_hook
- [x] Version listing endpoint (viewer+) tenant-scoped for brand staff with audited 404 outside scope. Evidence: src/api/policy_routes.py, tests/integration/test_policy.py::TestPolicyApi
- [x] Tests: EC-P-01 to EC-P-12 named, resolver ordering, publish validation, invalidation call. Evidence: tests/unit/test_policy.py, tests/integration/test_policy.py (14 tests)
- [x] Policy versions page at `/policies` for viewer and higher with tenant-scoped version listing and admin publish form (ED-59). Evidence: src/api/page_routes.py policies_page, src/policies/service.py list_tenant_codes, frontend/templates/policies.html, frontend/static/app.js setupPolicyForm, tests/integration/test_policy.py::TestPolicyApi::test_policy_page_is_role_gated_and_scoped

## Out of scope
- The semantic cache internals (t-v1-cache-limits).

## Edge cases
- Two versions same effective date: tie break deterministic and recorded (EC-P-11).
- Malformed publish: rejected, old version untouched (EC-P-09).

## Verification
- [x] pytest green with EC-P named tests. Evidence: pytest tests/unit/test_policy.py and tests/integration/test_policy.py passed
- [x] Publish then ask: version recorded on the decision matches the effective date rule. Evidence: tests/integration/test_policy.py::test_future_publish_keeps_old_version_until_date and ::test_in_flight_resolved_policy_stays_pinned

## Definition of Done
- [x] All subticket checkboxes checked with evidence. Every box ticked with the files and tests above
- [x] A policy change needs no redeploy and every decision records its version Evidence: publish API tests and decision policy_version assertions in eval and integration tests
