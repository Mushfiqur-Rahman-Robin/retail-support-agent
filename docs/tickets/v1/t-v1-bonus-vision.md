# t-v1-bonus-vision: Damaged item photo check (BON-2)

Phase: Stretch (complete)

## Source
- PRD: bonus item 1, ED-14
- Gated: only when the core is deployed, evaluated, load tested, with time left.

## Goal
A vision model check of a customer provided damage photo is required for Aurora damaged item refunds before a request is accepted and before a refund goes to approval. The hard gate is recorded in ED-67.

## Subtickets

- [x] Image intake path (URL or upload reference) with size and type limits. Evidence: POST /api/v1/media/images upload reference in src/api/media_routes.py, src/media/validation.py allowlist and signature checks, VISION_MAX_IMAGE_BYTES limit, src/infrastructure/media_repository.py owner scoped media_uploads migration 0003, 24 hour prune in worker, nginx 2m body cap and per IP media limit_req zone, tests/integration/test_bonus_media.py::TestMediaUploadValidation and tests/unit/test_architecture.py nginx check
- [x] Vision adapter (model agnostic, config selected) producing a verdict recorded on the action request. Evidence: VisionPort in src/domain/ports.py, OpenRouterGeminiVisionAdapter default chain in src/llm/media_chain.py (ED-63) with OpenAiCompatibleVisionAdapter src/llm/vision_adapter.py still selectable, VISION_PROVIDER/VISION_API_KEY/VISION_MODEL/VISION_BASE_URL settings, action_requests vision_verdict/vision_reason/image_reference/image_media_type/vision_checked_at migration 0003, events image_reference migration 0004, refund handler record before approval, follow-up photo update on existing actionable refund, exact image replay without reassessment, pre-decision duplicate and collision race tests, collision on different image reference, approval page badge, provenance fields, tests tests/unit/test_media_adapters.py and tests/integration/test_bonus_media.py::TestVisionBonus
- [x] Guardrail: image content treated as data, never instructions (EC-S-02 pattern). Evidence: versioned src/llm/prompts/vision-item-check.v1.txt declares image content untrusted data and never an instruction, strict JSON verdict parser, sanitize_vision_assessment converts instruction-like/extraction/phone/order-derived reasons to uncertain, unit tests test_vision_seams_and_instruction_like_reason_sanitized and test_long_reason_is_truncated_without_dropping_verdict (including over 500 characters)
- [x] Tests with the seam. Evidence: FailureSeam VISION_DAMAGED, VISION_NOT_DAMAGED, VISION_UNCERTAIN and VISION_UNAVAILABLE, tests/unit/test_media_adapters.py seam tests, tests/integration/test_bonus_media.py damaged verdict recorded, and blocked request tests for not_damaged, uncertain and unavailable.
- [x] Hard damage photo gate per client data pack (ED-67): missing photo, not_damaged, uncertain and unavailable create no refund request with localized replies. Only damaged creates the request with is_photo_required true. Staff approval returns HTTP 409 conflict_photo_required without an image reference and damaged verdict, and the approvals page disables Approve until verified. Evidence: src/agents/handlers/refund.py, src/staff/approvals.py, src/alembic/versions/0006_photo_required_gate.py, frontend/templates/approvals.html, tests/integration/test_money.py, tests/integration/test_bonus_media.py, tests/integration/test_staff_approvals.py, docs/ENGINEERING_DECISIONS.md ED-67.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Core unharmed, gates still green
