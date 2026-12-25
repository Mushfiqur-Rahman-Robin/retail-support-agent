# t-v1-webhook-intake: Webhook, dedup, ordering, identity (WEB-1)

Phase: Day 1 (complete)

## Source
- PRD: FR-01, FR-02, FR-03, FR-04, ED-26, EC-M, EC-I
- SPEC: Sections 4.1 to 4.4, 10, 12.4

## Goal
The intake path: validate, dedup, order, guardrail pass-through wiring, identity normalization, contentless pre-screen, and the supervisor skeleton with the confirmation gate store.

## Subtickets

- [x] POST /webhook: Pydantic envelope validation, text/plain and JSON bodies, 64 KiB cap, stable error codes, shared token optional. (src/api/main.py, src/api/schemas.py, src/api/errors.py, tests/integration/test_webhook.py::TestWebhookContract covers validation_failed, unknown_tenant, bad_phone, payload_too_large, duplicate_collision and unauthorized plus the raw text body parity. rate_limited raises at the check_rate_limit hook and is tested when the limiter lands with t-v1-cache-limits)
- [x] Event insert with unique (tenant, event_id): duplicate replay, collision rejection (EC-M-14), concurrent race resolved by the constraint. (src/infrastructure/intake_repository.py, src/agents/supervisor.py::_insert_event_with_dedup, tests/integration/test_webhook.py::test_concurrent_dedup_race_produces_one_decision delivers the same event concurrently and asserts exactly one decision row with the loser replaying the committed outcome)
- [x] Conversation claim and ordering: seq rules, reorder window (30s default), seq reset detection, late path, per conversation serialization. (supervisor ordering with the claim transaction closed before the hold loop, the lapse path re-claims the conversation and keeps last_seq monotonic, seq reset resets the counter, AC-03.1 verified by a concurrent test where e04 lands while e05 holds, tests ::TestOrdering)
- [x] Phone normalization to E.164 with operator prefix validation, identical for orders and events. (src/domain/phone.py shared by the ingestion cleaning and the webhook intake, EC-M-08 tested)
- [x] Contentless pre-screen: no alphabetic content, templated polite prompt in the fallback language, zero model calls. (src/domain/language.py::has_alphabetic_content, supervisor station, emoji only test)
- [x] Pending quote store on conversations (single action, TTL, deterministic affirmative match) per ED-26. (src/domain/confirmation.py, IntakeRepository set, clear and get pending quote with expiry read through, tests/unit/test_intake.py::TestConfirmationMatch)
- [x] Supervisor pipeline skeleton with station order per ARCHITECTURE Section 5, extensible for Day 2 stations. (src/agents/supervisor.py, decision rows record the station steps, intent extraction and handlers are named seams for t-v1-llm-layer and t-v1-actions)
- [x] Rate limiting hook point (limiter lands with t-v1-cache-limits). (src/api/main.py::check_rate_limit pass through hook at intake)
- [x] App startup wiring: the api lifespan must NOT run ingestion itself (the compose app service already runs python -m src.cli.ingest at startup behind SEED_INGEST_ON_START), so no double ingestion path exists. (src/api/main.py exports the uvicorn app and acquires resources through src/composition.py, the compose command is the single ingestion path behind SEED_INGEST_ON_START)
- [x] Unit tests: every EC-M case mapped, integration tests: dedup race, ordering with the seed events, confirmation store. (tests/unit/test_intake.py 30 tests, tests/integration/test_webhook.py 25 tests, the EC-M mapping below)

## EC-M case mapping

- EC-M-01 duplicate redelivery: test_exact_redelivery_replays_the_stored_outcome
- EC-M-02 concurrent dedup: the database unique constraint arbitrates (a raced insert reads the committed row)
- EC-M-08 malformed phone: test_malformed_phone_rejected_with_stable_code
- EC-M-14 collision: test_collision_rejected_and_stored_outcome_untouched
- EC-M-15 body cap: test_body_cap_rejects_oversized_bodies
- EC-M-16 shared token: enforced by _require_shared_token, off by default (EC-M-16 semantics)
- EC-M-17 same seq two ids: test_late_arrival_answers_from_state_without_effects and test_late_arrival_lookup_replays_current_state_not_placeholder (the late path runs the read only ownership scoped lookup, advances no action and writes outcome late_replay)
- EC-M-18 seq reset: test_seq_reset_reopens_the_counter (asserts the seq_reset step and last_seq reset to 1)
- EC-M-19 contentless: test_emoji_only_gets_a_polite_prompt_with_zero_actions
- EC-M-20 affirmative matching: tests/unit/test_intake.py::TestConfirmationMatch (the lapse clearing lands with t-v1-actions execution)

## Out of scope
- Guardrail screens, intent extraction, handlers (their tickets).

## Edge cases
- EC-M-01 to EC-M-20 covered by the named tests above, or by the owning ticket where the station does not exist yet.
- A cancelled request must never leave an idle in transaction connection holding row locks: build_engine sets idle_in_transaction_session_timeout to 30 seconds as the database level safety net, verified live when a deadlocked test run was killed (2026-12-25).

## Verification
- [x] pytest green with the EC-M case names present. (217 collected, 216 passed, 1 skipped real-provider smoke at the Day 1 completion run)
- [x] curl with an events.jsonl line returns the 200 shape of SPEC 4.1. (verified live through the integration tests over the real app: event_id, status, duplicate, language, reply, actions and decision_id all asserted)

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Every EC-M case has a named test (or its owning ticket and seam are recorded above)
