# t-v1-bonus-voice: Bangla voice message (BON-3)

Phase: Stretch (complete)

## Source
- PRD: bonus item 2, ED-14
- Gated: only when the core is deployed, evaluated, load tested, with time left.

## Goal
A Bangla voice message handled like text through an ASR adapter before the normal pipeline.

## Subtickets

- [x] Audio intake path with format and size limits. Evidence: POST /api/v1/media/audio in src/api/media_routes.py, VOICE_MAX_AUDIO_BYTES, audio type allowlist and magic bytes in src/media/validation.py, owner scoped media_uploads migration 0003 and events voice_reference migration 0004, tests/integration/test_bonus_media.py::TestMediaUploadValidation and TestVoiceBonus
- [x] ASR adapter (model agnostic, config selected) producing text, then the normal pipeline. Evidence: AsrPort in src/domain/ports.py, OpenRouterGeminiAsrAdapter default chain in src/llm/media_chain.py (ED-63) with speech-transcribe v1 prompt for OpenRouter, Gemini Transcribe 1 model gemini-transcribe-1 via GEMINI_TRANSCRIBE_MODEL for Gemini fallback (ED-64), pinned pricing and media usage cost records, and OpenAiCompatibleAsrAdapter src/llm/asr_adapter.py still selectable, ASR_PROVIDER/ASR_API_KEY/ASR_MODEL/ASR_BASE_URL settings, src/api/main.py resolves voice_ref to transcript text before process_delivery, provider failure returns 502 provider_error and inserts no event, tests tests/unit/test_media_adapters.py and tests/integration/test_bonus_media.py::TestVoiceBonus including duplicate voice replay without ASR re-run, pre-decision exact duplicate race replay and collision audit
- [x] Language register preserved for the reply (the reply mirrors the transcribed language). Evidence: voice seam Bangla transcript returns response language bn and reply through normal detection, decision step records voice transcription, test test_voice_seam_transcribes_bangla_then_normal_pipeline
- [x] Tests with the seam. Evidence: FailureSeam VOICE_BANGLA and VOICE_UNAVAILABLE, unit seam tests, integration tests voice transcript processed and unavailable returns provider_error without event, foreign reference returns 404 in scope

## Out of scope
- Real time live voice call (telephony gateway, streaming speech recognition and text to speech). Not in the PRD bonus definition and no telephony or TTS provider is provisioned. The Bangla voice message upload and transcription path is implemented and documented in RUNBOOK Section 8a.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Core unharmed, gates still green
