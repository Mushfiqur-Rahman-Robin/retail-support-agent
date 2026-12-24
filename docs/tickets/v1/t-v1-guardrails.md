# t-v1-guardrails: Input and output guardrails (GRD-1)

Phase: Day 2 (pending)

## Source
- PRD: FR-16, U-02, EC-S-01, EC-S-02, EC-S-09, EC-I-08
- SPEC: Section 9

## Goal
Both guardrails fail closed: rule screens first, classifier only for uncertainty, block reasons recorded, blocked drafts replaced by safe templates in language.

## Subtickets

- [ ] Input screens: override patterns, data extraction asks, third party probes, abuse lexicon, out-of-scope asks (EC-S-09), all config listed.
- [ ] Uncertain input: classifier call (fail closed to block).
- [ ] Output checks: foreign references, foreign personal data, invented numbers, warranty durations, instruction-like content, then a classifier screen.
- [ ] Blocked input: templated refusal in language, nothing executes, flag and reason on the decision.
- [ ] Blocked draft: templated safe reply in language, block reason recorded.
- [ ] Thresholds configuration only, fail closed default (U-02).
- [ ] Tests: e07, e10, EC-S-01, EC-S-02, EC-S-09, EC-I-08 named, false positive check (legitimate messages pass).

## Out of scope
- The refusal templates themselves (t-v1-lookup-templates owns the template files).

## Edge cases
- Classifier unavailable: fail closed to block (EC-F-01 degrades safely).
- Injection via stored content: escaped rendering (EC-S-02).

## Verification
- [ ] pytest green with named attack cases and false-positive checks.
- [ ] Every blocked path records its reason.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Zero harmful content passes, zero legitimate message blocked in the test set
