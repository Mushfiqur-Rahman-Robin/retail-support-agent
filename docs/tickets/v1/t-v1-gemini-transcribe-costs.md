# t-v1-gemini-transcribe-costs: Gemini Transcribe 1 voice fallback and media cost accounting (MED-2)

Phase: Day 3 (owner polish, complete locally)

## Source
- Owner instruction 2026-12-26: check whether Gemini can do voice transcription with another model, keep cost metrics for it, cover all grounds and keep docs and tests current.
- SPEC Section 8, Section 15, Section 18, FR-09, FR-13, FR-14, FR-18, FR-23, FR-25, ED-21, ED-23, ED-52, ED-53, ED-63, ED-64, U-05, U-06.

## Goal
Gemini voice fallback uses a working dedicated transcription model, and every successful vision and speech media call carries provider reported token usage and Decimal cost into llm_usage, kpi_messages and analytics.

## Subtickets

- [x] Add `GEMINI_TRANSCRIBE_MODEL` typed setting defaulting to `gemini-transcribe-1`, validate it against the pricing table at startup and add an inert `.env.example` placeholder. Evidence: src/config/settings.py, .env.example, tests/unit/conftest.py, tests/unit/test_config.py.
- [x] Verify Gemini model availability, audio support, Bengali Bangladesh support and pricing against official Gemini API docs and model list, and run a minimal live probe. Evidence: Gemini model list showed gemini-transcribe-1 with generateContent, a live tiny synthetic WAV returned a transcript with 71 prompt tokens and 11 completion tokens, and pricing verified on 2026-12-26 at 1.25 USD per 1M audio input tokens and 7.50 USD per 1M text output tokens.
- [x] Route Gemini voice fallback through a dedicated generateContent inlineData audio-only request with plain transcript parsing. OpenRouter primary continues to use the versioned speech-transcribe-v1 prompt and JSON output. Evidence: src/llm/media_chain.py, tests/unit/test_media_adapters.py.
- [x] Carry provider reported prompt, completion and cached token usage through AsrTranscript and VisionAssessment for OpenRouter and Gemini media replies. Evidence: src/domain/media.py, src/llm/provider_schemas.py, src/llm/media_chain.py, tests/unit/test_media_adapters.py.
- [x] Add pinned pricing for gemini-transcribe-1 and the verified OpenRouter audio input rate, with audio-aware Decimal cost math and tests. Evidence: src/config/pricing.py, tests/unit/test_config.py.
- [x] Build priced LlmUsageRecords for successful media calls, attach them to the resolved envelope and seed them into message telemetry so they flush with the decision id, recording call types speech and vision and flowing into kpi_messages, analytics spend and provenance. Evidence: src/media/service.py, src/api/main.py, src/agents/supervisor.py, src/infrastructure/usage_repository.py, src/alembic/versions/0005_message_types_media_usage.py, tests/unit/test_media_adapters.py, tests/integration/test_bonus_media.py.
- [x] Deterministic seams and unpriced optional OpenAI compatible overrides do not fabricate zero cost rows. Default chain models are priced and startup fails for an unpriced GEMINI_TRANSCRIBE_MODEL. Evidence: src/media/service.py, tests/unit/test_media_adapters.py::TestMediaUsageAccounting, tests/unit/test_config.py.
- [x] Refresh docs and tickets: ED-64, PRD media note, SPEC media prompt, schema and pricing surfaces, RUNBOOK media operations, ARCHITECTURE dependencies and audit flow, README configuration and media scope, CHANGELOG, TASKS, coverage map, TRACEABILITY_MATRIX, PLANNING, index, AI_TOOLING, MUST_DO_CHECKS, local manual test sheet and owner actions. Evidence: docs/ENGINEERING_DECISIONS.md, docs/PRD.md, docs/SPEC.md, docs/RUNBOOK.md, docs/ARCHITECTURE.md, README.md, docs/CHANGELOG.md, docs/TASKS.md, docs/tickets/v1/README.md, docs/TRACEABILITY_MATRIX.md, docs/PLANNING.md, docs/index.md, docs/AI_TOOLING.md, docs/MUST_DO_CHECKS.md, `.test-questions.local.md`, `.owner-actions.local.md`.

## Out of scope
- Buying provider credits or changing OpenRouter account balance.
- Streaming or live telephony transcription and text to speech.
- Cost accounting for optional OpenAI compatible override models that are not in the built-in verified pricing table.

## Edge cases
- OpenRouter primary failure falls back to Gemini Transcribe 1 with the same bounded timeout and strict audio MIME mapping.
- Gemini Transcribe 1 returns plain text, not JSON, and an empty transcript remains a typed MediaProviderError.
- Invalid media token accounting raises a typed MediaProviderError rather than storing a negative or fabricated cost.
- Seam providers report provider `seam` and are not written to llm_usage. The default OpenRouter and Gemini chain writes decimal cost rows.

## Verification
- [x] Unit tests cover new settings and pricing, audio input rate math, Gemini Transcribe request shape, token usage parsing, usage record cost, seam and override behavior. Evidence: tests/unit/test_media_adapters.py, tests/unit/test_config.py.
- [x] Integration tests cover media usage rows, kpi cost and provider calls, prompt versions and event classification. Evidence: tests/integration/test_bonus_media.py::TestMediaUsageAndMessageTypes.
- [x] Live minimal Gemini Transcribe 1 adapter probe returned provider gemini, model gemini-transcribe-1, transcript text, 71 prompt tokens, 11 completion tokens and recorded cost 0.000171 USD.
- [x] Final local quality gates and end to end gate pass recorded. Evidence: pytest 592 passed, 1 skipped, 84.49% overall coverage, ruff, format, mypy, pyright, bandit, vulture, pip-audit, mkdocs strict, detect-secrets and node --check green, and `./e2e_implementation_verification.sh` PASS 58 FAIL 0 WARN 2 SKIP 2 on 2026-12-26.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Tests and docs updated in the same change
- [x] Owner actions file updated
- [x] Final quality gates green with evidence recorded
