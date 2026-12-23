---
name: quality-gates
description: Multi-perspective product quality gate. Review an implementation from five roles — Product Manager, Solution Architect, Software QA Engineer, DevOps, and CTO — and synthesize a single go/no-go decision. Use before merge or release when a feature is "done".
license: MIT
---

# Skill: Quality Gates

## Purpose
A single implementation can be correct yet wrong: it may work but not meet the product goal, violate the architecture, lack test coverage, be un-deployable, or create long-term technical debt. This skill reviews one implementation from **five independent perspectives** and reduces them to a single go/no-go verdict. Each perspective has its own checklist; a blocking finding from *any* perspective blocks the release.

The five lenses are deliberately distinct so that a strength in one area cannot mask a weakness in another. There is no averaging: **one red gate = red overall**.

---

## When to Use

- When a task or feature is marked "done" and is about to be merged
- Before a release, as part of the pipeline with `verify-alignment`
- After each implementation iteration, if `best-practice-advocate` flagged architectural concerns
- Whenever the user asks "is this actually done / is this ready?"

---

## The Five Perspectives

### 1. Product Manager (PM) — "Did we build the right thing?"
Focus: requirements coverage, user value, scope, acceptance criteria.

Checklist:
- [ ] Every acceptance criterion in `PRD.md` for this feature is satisfied and demonstrable
- [ ] The feature solves the user problem it was intended to solve (no gold-plating, no drift)
- [ ] Scope matches the requirement — no missing scope, no unrequested scope creep
- [ ] Edge cases from the PRD are handled (not just the happy path)
- [ ] The behavior matches the user story, not the developer's interpretation of it
- [ ] Any spec changes made *during* implementation were agreed, not unilateral
- [ ] Non-functional expectations (performance, accessibility, UX) from the PRD are met

Blocking finding = a stated requirement or acceptance criterion is not met or was silently changed.

### 2. Solution Architect (SA) — "Is the solution sound and maintainable?"
Focus: architecture fit, module boundaries, data integrity, evolvability.

Checklist:
- [ ] The change respects module boundaries (no cross-module internals access, no shared tables)
- [ ] It follows the architecture in `ARCHITECTURE.md` (or `ARCHITECTURE.md` was updated with rationale)
- [ ] Data model changes are backward-compatible (additive, no destructive migration without a plan)
- [ ] The right abstraction level: no over-engineering, no premature generalization
- [ ] Dependencies flow one way; no circular dependencies introduced
- [ ] Cross-module communication uses contracts/events, not direct calls or DB joins
- [ ] The design does not paint the project into a corner for a known near-term requirement
- [ ] New external services/dependencies are justified and documented (ADR if significant)

Blocking finding = a violation of the agreed architecture or a design decision that introduces unacceptable future cost.

### 3. Software QA Engineer (SQA) — "Is it correct and covered?"
Focus: tests, edge cases, error handling, quality of verification.

Checklist:
- [ ] Unit tests cover the new logic, including error and edge cases (not just happy path)
- [ ] Integration tests cover the module's interaction with its dependencies
- [ ] End-to-end / acceptance tests prove the PRD acceptance criteria
- [ ] Negative cases are tested: invalid input, missing auth, not-found, conflict, concurrency
- [ ] Test coverage meets the project threshold; no meaningful untested branch
- [ ] Tests are deterministic and do not depend on external services (mocked/faked)
- [ ] Error handling paths are exercised, not just success paths
- [ ] No flaky tests; no skipped/disabled tests left behind without justification
- [ ] The test plan in `docs/tickets/` (if any) is fully satisfied

Blocking finding = a critical path is untested, tests are flaky or disabled, or coverage dropped below threshold.

### 4. DevOps Engineer — "Can we ship and run it safely?"
Focus: deployability, configuration, secrets, observability, rollback.

Checklist:
- [ ] The change deploys cleanly through the CI/CD pipeline (all CI gates pass)
- [ ] All required environment variables/secrets are documented and provisioned
- [ ] No secrets, credentials, or `.env` committed or logged
- [ ] Database migrations are tested in staging and reversible (or a forward-fix plan exists)
- [ ] Health checks and smoke tests cover the new behavior
- [ ] Logging/metrics exist for the new operation; errors are diagnosable
- [ ] Rollback plan is known and verified for this change
- [ ] Resource usage (DB connections, memory, timeouts) is within safe limits
- [ ] External dependency failures degrade gracefully (timeouts, retries, circuit breaker)

Blocking finding = the change cannot be safely deployed, monitored, or rolled back.

### 5. CTO — "Is this the right long-term trade-off?"
Focus: technical debt, security posture, cost, strategic risk.

Checklist:
- [ ] Security: no injection, auth/authorization enforced, input validated, sensitive data protected
- [ ] The change adds acceptable technical debt, with known repayment (not "we'll fix later" for a risk)
- [ ] Dependencies are stable, maintained, and licensed appropriately (see `dependency-stability`)
- [ ] Performance/scalability is adequate for the expected load; no obvious bottleneck introduced
- [ ] No violation of compliance, licensing, or data-handling obligations
- [ ] The team can maintain this code without the original author (no single-person knowledge silo)
- [ ] The change aligns with the product's stated direction (no strategic dead-end)
- [ ] Total cost of ownership (ops, maintenance, onboarding) is justified by the value

Blocking finding = a security vulnerability, unacceptable tech debt, or a strategic risk introduced without conscious approval.

---

## Synthesis

Produce a table like this, then the verdict:

| Perspective | Status | Notes |
|---|---|---|
| Product Manager | ✅ / 🟡 / 🔴 | ... |
| Solution Architect | ✅ / 🟡 / 🔴 | ... |
| Software QA | ✅ / 🟡 / 🔴 | ... |
| DevOps | ✅ / 🟡 / 🔴 | ... |
| CTO | ✅ / 🟡 / 🔴 | ... |

### Verdict
- ✅ **Go** — all five perspectives green (or yellow with tracked, non-blocking notes).
- 🟡 **Conditional go** — only yellow findings, none blocking; list the follow-up items with owners.
- 🔴 **No-go** — at least one blocking (red) finding. State which perspective, the exact finding, and what must change.

**Rule:** a red from any perspective is a red overall. A feature cannot be "good enough in code" if it fails the product goal, is unshippable, or is a security risk.

---

## Common Mistakes

- Running only one or two perspectives (e.g. only QA) and calling it a full gate.
- Averaging scores — a critical security hole is not offset by great tests.
- Reviewing the diff instead of the *outcome* — the PM must verify behavior, not code style.
- Confusing "compiles and passes tests" with "done" — that is only the SQA lens.
- Deferring every finding to "later" instead of assigning an owner and a deadline for yellow items.

---

## Related Skills

- `verify-alignment` — the release gate this feeds into.
- `best-practice-advocate` — the architectural grill that runs during implementation.
- `security-auditer`, `test-runner`, `code-reviewer`, `deployment` — deeper checklists for specific lenses.
