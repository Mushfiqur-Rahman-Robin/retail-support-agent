# t-v1-lookup-templates: Order lookup, templates, ambiguity (LOOK-1)

Phase: Day 1 (complete)

## Source
- PRD: FR-06, FR-10, EC-A-08, EC-A-09
- SPEC: Sections 4.6, 4.10, 10

## Goal
Order lookup, all three register templates, ambiguity handling.

## Subtickets

- [x] Order lookup handler answering only from own order facts (src/agents/handlers/lookup.py, src/infrastructure/orders_repository.py, every query carries tenant and the owning phone, tests/integration/test_lookup.py)
- [x] Intent extraction wired to the pipeline through the LLM port (the intent-extractor-v1 agent, strict schema, one repair, fail closed to clarify on model failure EC-F-04, the supervisor verifies claims against the database before acting)
- [x] Ambiguity handling and the deterministic bare order id read shortcut: no explicit reference or a bare well formed order id answers from own orders only (EC-A-09, SPEC 4.6, test_ambiguous_reference_lists_own_orders, test_bare_order_id_shortcut_answers_without_a_model_script)
- [x] Quarantined orders answer honestly with the localized unknown-status template and handover offer, never an invented status (EV-18, test_quarantined_order_answers_honestly, tests/unit/test_intake.py::TestLocalizedUnknownStatusFallback)
- [x] Cross phone and cross tenant order ids answer as not found with no existence leak (AC-04.1, test_cross_phone_order_id_leaks_nothing)
- [x] The composer phrases the reply from resolved facts in the resolved register, with a deterministic facts reply in language when the model is down (EC-L-07, reply-composer-v1)
- [x] All three register templates for every user facing fallback (the eight templates in src/domain/templates/{bn,banglish,en}, the register distinctness test)
- [x] Handover intent creates the templated confirmation (the record and priority fields land with t-v1-actions which owns the handover writer)

## Out of scope
- Return window answers and delivery estimates (policy facts land with t-v1-policy: EV-03, EV-13, EV-14 run then).
- The output guardrail around the composed reply (t-v1-guardrails, FR-14 AC-14.2).

## Edge cases
- EV-17 ambiguity: covered. EV-18 quarantined status: covered. EV-26 unknown order id: covered.
- The delivery estimate caveat (EC-P-03) lands with t-v1-policy.

## Verification
- [x] pytest green with the lookup tests named above (217 collected, 216 passed, 1 skipped real-provider smoke at the Day 1 completion run)
- [x] The reply language mirrors the message register (the language tiers and the composer register request)

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Every lookup answer uses only the customer's own order facts for the exact (tenant, order_id, phone)
