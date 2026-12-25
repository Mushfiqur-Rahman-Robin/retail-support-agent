# t-v1-guardrails: Input and output guardrails (GRD-1)

Phase: Day 2 (complete)

## Source
- PRD: FR-16, U-02, EC-S-01, EC-S-02, EC-S-09, EC-I-08
- SPEC: Section 9

## Goal
Both guardrails fail closed: rule screens first, classifier only for uncertainty, block reasons recorded, blocked drafts replaced by safe templates in language.

## Subtickets

- [x] Input screens: override patterns, data extraction asks, third party probes, abuse lexicon, out-of-scope asks (EC-S-09), all config listed. Evidence: src/guardrails/screens.py, tests/unit/test_guardrails.py::TestInputScreens
- [x] Uncertain input: classifier call (fail closed to block). Evidence: src/guardrails/service.py, tests/unit/test_guardrails.py::TestInputClassifier
- [x] Output checks: foreign references, foreign personal data, invented numbers, warranty durations, instruction-like content, then a classifier screen. Evidence: src/guardrails/screens.py, tests/unit/test_guardrails.py::TestOutputScreens
- [x] Blocked input: templated refusal in language, nothing executes, flag and reason on the decision. Evidence: src/guardrails/service.py, tests/integration/test_guardrails.py::TestInputGuardrailIntegration
- [x] Blocked draft: templated safe reply in language, block reason recorded. Evidence: src/guardrails/service.py, tests/integration/test_guardrails.py::TestOutputGuardrailIntegration
- [x] Thresholds configuration only, fail closed default (U-02). Evidence: src/guardrails/service.py calls with Settings timeouts and classifier fail closed, tests ::test_classifier_unavailable_fails_closed
- [x] Tests: e07, e10, EC-S-01, EC-S-02, EC-S-09, EC-I-08 named, false positive check (legitimate messages pass). Evidence: tests/unit/test_guardrails.py, tests/integration/test_guardrails.py

## Out of scope
- The refusal templates themselves (t-v1-lookup-templates owns the template files).

## Edge cases
- Classifier unavailable: fail closed to block (EC-F-01 degrades safely).
- Injection via stored content: escaped rendering (EC-S-02).

## Verification
- [x] pytest green with named attack cases and false-positive checks. Evidence: pytest tests/unit/test_guardrails.py and tests/integration/test_guardrails.py passed
- [x] Every blocked path records its reason. Evidence: decision steps guardrail_in and guardrail_out record verdict and reason, asserted in integration tests

## Definition of Done
- [x] All subticket checkboxes checked with evidence. Every box ticked with the files and tests above
- [x] Zero harmful content passes, zero legitimate message blocked in the test set Evidence: test_legitimate_customer_messages_do_not_false_block and guardrail integration false positive checks
