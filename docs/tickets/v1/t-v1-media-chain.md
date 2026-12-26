# t-v1-media-chain: OpenRouter primary and Gemini fallback media providers (MED-1)

Phase: Day 3 (owner polish, complete locally)

## Source
- Owner instruction 2026-12-26: configure vision and voice within the current scope using OpenRouter primary and Gemini fallback, reuse the existing multimodal provider keys carefully, keep the damage photo gate soft, push the recent changes, and keep docs and tests current.
- SPEC Section 8, Section 18, FR-01, FR-09, FR-13, FR-14, FR-18, U-05, U-06, ED-21, ED-52, ED-53, ED-55, ED-62, ED-63.

## Goal
Damage photo checks and Bangla voice transcription work with the existing OpenRouter and Gemini multimodal credentials instead of requiring separate media provider keys, fall back safely from OpenRouter to Gemini, keep the photo gate advisory as instructed, and keep every provider request shape strict, bounded and secret safe.

## Subtickets

- [x] MediaProvider gains OPENROUTER_GEMINI and both VISION_PROVIDER and ASR_PROVIDER default to it while openai_compatible remains selectable. Evidence: src/config/enums.py, src/config/settings.py, .env.example, tests/unit/test_config.py::TestDefaults, tests/unit/test_media_adapters.py::TestOpenRouterGeminiMediaChain::test_composition_selects_chain_by_default_and_openai_override.
- [x] OpenRouter primary media adapter for vision and speech uses the existing OPENROUTER_API_KEY with OPENROUTER_FALLBACK_API_KEY rotation on 401/402/403, OPENROUTER_BASE_URL and OPENROUTER_MODEL. Vision sends POST /chat/completions with an image_url data URL. Voice sends input_audio with raw base64 and the upload format label. Evidence: src/llm/media_chain.py, tests/unit/test_media_adapters.py::TestOpenRouterGeminiMediaChain.
- [x] Gemini direct fallback uses the existing GEMINI_API_KEY and GEMINI_MODEL with generateContent inlineData mimeType, base64 data, systemInstruction and JSON responseMimeType. Any OpenRouter MediaProviderError including HTTP failure, timeout or invalid output falls back to Gemini, and both providers failing remains fail closed. Evidence: src/llm/media_chain.py, tests/unit/test_media_adapters.py::TestOpenRouterGeminiMediaChain.
- [x] New versioned speech-transcribe-v1 prompt treats audio as untrusted data, never instructions, preserves the spoken language without translating or answering, and returns strict JSON text. Prompt store knows the new id and tests cover the prompt content. Evidence: src/llm/prompts/speech-transcribe.v1.txt, src/llm/prompts.py, src/llm/prompts/README.md, tests/unit/test_prompts.py.
- [x] Media chain adapters are wired at composition time only and return provider and model metadata through the existing VisionAssessment and AsrTranscript ports. Upload allowlists map to provider format and MIME names. Evidence: src/composition.py, src/llm/media_chain.py, tests/unit/test_media_adapters.py::TestMediaValidation::test_media_chain_maps_cover_every_allowed_voice_upload_type.
- [x] UI provider readiness badges reflect the configured media provider, so the default OpenRouter and Gemini chain shows ready without dedicated VISION_API_KEY or ASR_API_KEY. Evidence: src/config/settings.py properties is_vision_provider_ready and is_voice_provider_ready, src/api/page_routes.py, tests/unit/test_config.py::TestMediaProviderReadiness, tests/integration/test_site_access.py.
- [x] Damage photo gate initially stayed soft under ED-63 with no exchange action, later superseded by the hard gate in ED-67 and t-v1-photo-gate-hardening. Evidence: ED-63, ED-67, docs/PRD.md media provider note, `.owner-actions.local.md`.
- [x] Docs and tickets refreshed: ED-63, PRD bonus note, SPEC media prompts and configuration, RUNBOOK media operations, ARCHITECTURE dependencies, README configuration and media scope, CHANGELOG Unreleased, TASKS, coverage map, TRACEABILITY_MATRIX, PLANNING, index, AI_TOOLING, bonus vision and voice tickets, local test sheet and owner actions. Evidence: docs/ENGINEERING_DECISIONS.md, docs/PRD.md, docs/SPEC.md, docs/RUNBOOK.md, docs/ARCHITECTURE.md, README.md, docs/CHANGELOG.md, docs/TASKS.md, docs/tickets/v1/README.md, docs/TRACEABILITY_MATRIX.md, docs/PLANNING.md, docs/index.md, docs/AI_TOOLING.md, `.test-questions.local.md`, `.owner-actions.local.md`.

## Out of scope
- Live VPS deployment, DNS, TLS, repository secret updates and dev to main release (owner gates in t-v1-release).
- Hard damage-photo refund gating was out of scope under ED-63 and was later added by a new owner decision in ED-67. Exchange execution and partial refunds remain out of scope.
- Telephony gateways, streaming speech recognition and text to speech.

## Edge cases
- OpenRouter 401/402/403 rotates to OPENROUTER_FALLBACK_API_KEY within the same bounded attempt budget. If no fallback exists or the fallback fails, the Gemini direct fallback runs.
- OpenRouter timeout, transport error, non-200 status, malformed JSON, missing content or invalid strict JSON output triggers the Gemini fallback.
- Upload allowlists cover wav, x-wav, mpeg, mp3, ogg and webm. Each maps to a provider format label or Gemini MIME type before any provider request.
- If both providers fail, vision records the existing unavailable verdict and voice returns HTTP 502 provider_error without inserting an event.
- Provider credentials are checked for readiness only as booleans. Key values are never logged, rendered or committed.

## Verification
- [x] Unit tests use MockTransport and deterministic seams for OpenRouter and Gemini vision and voice paths, credential rotation, timeout and malformed output fallback, mapping coverage, prompt content, provider readiness and composition selection. Evidence: tests/unit/test_media_adapters.py, tests/unit/test_config.py, tests/unit/test_prompts.py, tests/integration/test_site_access.py.
- [x] Full local quality gates and final evidence counts recorded after verification. Evidence: pytest 580 passed, 1 skipped, 84.26% overall coverage. Ruff, format, mypy, pyright, bandit, vulture, pip-audit, mkdocs strict, detect-secrets and node --check green. Local end to end gate PASS 58 FAIL 0 WARN 2 SKIP 2 on 2026-12-26. ED-63 commits 91e09ba and dbcdadf were pushed to `origin/dev` after owner approval and CI run 51920929216 passed on dbcdadf. One minimal live vision probe through OpenRouter succeeded with strict JSON verdict `uncertain`. The minimal live voice probe hit OpenRouter HTTP 402 (audio requires at least $0.50 account balance) then Gemini HTTP 429 provider quota, so live voice remains quota blocked and no funds were added.
- [x] Documentation refreshed with the final local verification and live probe evidence. Evidence: docs/CHANGELOG.md, docs/AI_TOOLING.md, docs/TRACEABILITY_MATRIX.md, docs/MUST_DO_CHECKS.md, docs/RUNBOOK.md, `.owner-actions.local.md`.
- [x] Follow-up amendments landed under MED-2, MSG-1 and ALN-1: Gemini voice fallback moved to the dedicated gemini-transcribe-1 model with media cost metrics (ED-64), event message types plus advisory photo gate clarification added (ED-65), and customer-facing photo reply wording aligned to the advisory behavior with the U-19 history owner decision recorded (ED-66), later superseded by the hard photo gate (ED-67). Evidence: docs/tickets/v1/t-v1-gemini-transcribe-costs.md, docs/tickets/v1/t-v1-message-types.md, docs/tickets/v1/t-v1-alignment-closeout.md.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Tests and docs updated in the same change
- [x] Owner actions file updated
- [x] Final quality gates green with evidence recorded
