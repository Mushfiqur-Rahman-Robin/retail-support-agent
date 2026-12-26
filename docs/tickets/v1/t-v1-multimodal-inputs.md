# t-v1-multimodal-inputs: multimodal input combinations and Bangladeshi tone prompt (MMI-1)

Phase: Day 3 (owner polish, complete locally)

## Source
- Owner instruction 2026-12-26: confirm and support text, image, voice, voice plus text, image plus text and combined inputs, keep file count and total byte caps, update Bengali tone to natural Bangladeshi Bangla instead of Kolkata style, broaden retail support scenario coverage within the documented safe scope and keep docs and tests current.
- SPEC Section 4.1, Section 8, Section 18, FR-01, FR-13, FR-14, U-06, ED-52, ED-53, ED-62.

## Goal
Every supported combination of text, photo and voice is accepted safely with explicit caps, image-only messages get a clear localized prompt, voice plus typed text keeps both inputs, and new replies use a warm everyday Bangladeshi Bangla tone with broad retail support phrasing while keeping facts and safety deterministic.

## Subtickets

- [x] Webhook accepts text only, image only, voice only, image plus text, voice plus text, voice plus image and voice plus text plus image. Empty envelopes reject with validation_failed. Evidence: src/api/schemas.py, src/api/main.py, tests/unit/test_intake.py, tests/integration/test_bonus_media.py::TestMultimodalCombinations.
- [x] Voice plus text stores the transcript followed by the typed note marker on the event and decision while exact media redeliveries still skip provider calls and different typed text on the same event id is a duplicate collision. Evidence: src/api/main.py `_stored_voice_text_matches`, tests/integration/test_bonus_media.py::TestMultimodalCombinations::test_voice_plus_text_combines_transcript_and_typed_note.
- [x] Image-only messages run the vision check, skip intent extraction and return localized `image-received` templates in bn, banglish and en asking for order number and refund or exchange choice with zero money actions. Evidence: src/agents/supervisor.py `_contentless_reply`, src/domain/templates/*/image-received.txt, tests/integration/test_bonus_media.py::TestMultimodalCombinations::test_image_only_is_accepted_and_asks_for_order_details.
- [x] Combined media caps: `MEDIA_MAX_ATTACHMENTS` default 2 (maximum one image and one voice) and `MEDIA_MAX_TOTAL_BYTES` default 4,000,000 with settings defaults, `.env.example` placeholders, intake count check, pre-provider combined byte check and matching browser checks. Evidence: src/config/settings.py, .env.example, src/api/main.py, frontend/static/app.js, frontend/templates/index.html, tests/integration/test_bonus_media.py::TestMediaCaps.
- [x] Prompt version v2: `reply-composer.v2.txt` with everyday Bangladeshi Bangla guidance, no Kolkata or West Bengal literary forms, consistent আপনি address and broad supported scenario coverage. `intent-extractor.v2.txt` with Bangla, Banglish and English retail synonyms. v1 files remain loadable for replay and new calls record v2. Evidence: src/llm/prompts/reply-composer.v2.txt, src/llm/prompts/intent-extractor.v2.txt, src/agents/handlers/common.py, src/agents/handlers/lookup.py, src/agents/intent.py, tests/unit/test_prompts.py, tests/integration/test_observability.py.
- [x] Exchange policy questions answer from policy facts when the brand policy offers exchange and hand over on policy silence. Evidence: src/agents/handlers/policy.py, tests/unit/test_policy.py.
- [x] UI allows voice to combine with typed text and a photo, allows photo-only sends, enforces attachment count and total byte caps in the browser and shows the updated limits. Evidence: frontend/static/app.js, frontend/templates/index.html, src/api/page_routes.py, tests/integration/test_site_access.py.
- [x] Docs refreshed: ED-62, PRD FR-01/FR-13 surfaces, SPEC 4.1/7/8/18, RUNBOOK media operations, ARCHITECTURE overview and contentless step, README UI, configuration and media scope, CHANGELOG, TASKS, coverage map, TRACEABILITY_MATRIX, PLANNING, index, AI_TOOLING, VIDEO_SCRIPT, local manual test sheet and owner actions. Evidence: docs/ENGINEERING_DECISIONS.md, docs/PRD.md, docs/SPEC.md, docs/RUNBOOK.md, docs/ARCHITECTURE.md, README.md, docs/CHANGELOG.md, docs/TASKS.md, docs/tickets/v1/README.md, docs/TRACEABILITY_MATRIX.md, docs/PLANNING.md, docs/index.md, docs/AI_TOOLING.md, docs/VIDEO_SCRIPT.md, `.test-questions.local.md`, `.owner-actions.local.md`.

## Out of scope
- New money actions such as partial refunds or a separate exchange workflow.
- Real time telephony voice calling.
- Separate dedicated speech-to-text endpoints or telephony streaming beyond the multimodal media chain (ED-63).

## Edge cases
- Partial attachments: text only, image only, voice only and every two or three input combination are valid. Empty or whitespace-only content is rejected.
- Total byte cap is checked before any transcription or vision provider call so an over-limit message creates no event and cannot spend provider tokens.
- Voice plus typed text redelivery with the same typed note replays the stored outcome. Different typed text on the same event id returns duplicate_collision and audits the attempt.
- Image-only with vision unavailable still returns the safe image-received prompt and records the unavailable verdict in the decision step.

## Verification
- [x] Unit and integration tests cover schema combinations, empty rejection, voice plus text merge and collision, voice plus image and all three inputs together, image-only prompt, attachment count cap, total byte cap before provider calls, prompt v2 content, exchange policy routing and UI caps attributes. Evidence: tests/unit/test_intake.py, tests/unit/test_prompts.py, tests/unit/test_policy.py, tests/integration/test_bonus_media.py, tests/integration/test_site_access.py, tests/integration/test_observability.py.
- [x] Local quality gates and browser smoke pass on the final tree. Evidence: pytest 559 passed, 1 skipped, 84.24% overall coverage, ruff, format, mypy, pyright, bandit, vulture, pip-audit, mkdocs strict, detect-secrets and node --check green. Browser smoke passed `/access` form login, image plus text, image only, voice plus text plus image, media cap attributes, theme toggle, reset and mobile drawer checks without provider credits. Screenshots refreshed under `docs/assets/ui/`. The local end to end gate also passed PASS 58 FAIL 0 WARN 2 SKIP 2 on 2026-12-26. Recorded in docs/CHANGELOG.md and final handover notes.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Tests and docs updated in the same change
- [x] Owner actions file updated
