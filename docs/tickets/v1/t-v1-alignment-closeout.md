# t-v1-alignment-closeout: advisory damage photo reply wording alignment and U-19 history owner decision (ALN-1)

Phase: Day 3 (owner closeout, complete locally)

## Source
- Owner instruction 2026-12-26: push the local commits, keep the U-19 history as is with the updated codebase without a history rewrite, audit whether the photo required wording contradicts project docs, and confirm alignment before the next steps.
- PRD FR-09 and Section 20, SPEC 4.9, ED-06, ED-52, ED-53, ED-63, ED-65, ED-66 and U-19.

## Goal
Remove every remaining customer-facing contradiction with the advisory damage photo gate, keep the seed policy source byte identical, record the owner decision to keep existing history as is without a rewrite, and make status docs truthful and consistent before pushing dev.

## Subtickets

- [x] Exchange policy and refund policy replies ask the customer to share a damage photo if they have one in English, Banglish and Bangla instead of stating the photo is required. Evidence: src/agents/handlers/policy.py, src/agents/handlers/refund.py.
- [x] Evaluation check label and local manual test sheet use advisory requested photo wording. Evidence: src/eval/harness.py, `.test-questions.local.md`.
- [x] Integration tests lock the flagship refund reply and exchange policy reply to advisory wording without required or lagbe wording. Evidence: tests/integration/test_money.py, tests/integration/test_actions.py.
- [x] Record U-19 owner decision to keep existing git history as is without a rewrite across status docs, decision log, ticket tree, planning, traceability, AI tooling, changelog, agent instructions and local owner notes. Evidence: docs/ENGINEERING_DECISIONS.md ED-66, docs/PRD.md, docs/PLANNING.md, docs/TASKS.md, docs/tickets/v1/t-v1-docs.md, docs/tickets/v1/t-v1-release.md, docs/tickets/v1/t-v1-access-media-ui.md, docs/tickets/v1/t-v1-media-chain.md, docs/tickets/v1/README.md, docs/TRACEABILITY_MATRIX.md, docs/AI_TOOLING.md, docs/MUST_DO_CHECKS.md, docs/CHANGELOG.md, docs/index.md, AGENTS.md, CLAUDE.md, `.owner-actions.local.md`.
- [x] Keep the soft gate behavior unchanged and keep data/seed/policies/aurora.md byte identical as source policy context. Evidence: PRD FR-09, SPEC 4.9, ED-65, ED-66.

## Follow-up note
- The advisory reply wording from ALN-1 was superseded on 2026-12-26 by the hard damage photo gate in ED-67 and t-v1-photo-gate-hardening, which aligns with the client data pack Photo required policy and vision check before approval.

## Out of scope
- History rewrite or force push, exchange action execution, modifying seed data, spending provider credits or live deployment. Hard photo gating was out of scope for ALN-1 and was added later under ED-67.

## Edge cases
- The source seed policy says Photo required, which was advisory during ALN-1 and is now enforced as a hard gate by ED-67.
- All three reply registers stay within the existing policy facts and fail closed behavior.
- Existing tracked file scan and secrets baseline remain green with the accepted ancestral history phrase left untouched.

## Verification
- [x] Unit and integration tests cover the advisory reply wording, full pytest 593 passed, 1 skipped, 84.54% overall coverage. Evidence: tests/integration/test_money.py, tests/integration/test_actions.py.
- [x] Ruff, format, mypy, pyright, bandit, vulture, pip-audit, mkdocs strict, detect-secrets and node --check green, and `./e2e_implementation_verification.sh` PASS 59 FAIL 0 WARN 1 SKIP 2 on 2026-12-26.
- [x] Tracked U-19 scan green with no rewrite performed, and local dev stack healthy after verification.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Tests and docs updated in the same change
- [x] Owner actions file updated
- [x] Final quality gates green with evidence recorded
