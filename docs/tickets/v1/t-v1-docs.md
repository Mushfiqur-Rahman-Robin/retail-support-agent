# t-v1-docs: Documentation set (DOCS-1)

Phase: Day 0 (current phase)

## Source
- PRD: doc set commitment (Section 5.1), delivery outline Day 0 (Section 16)
- PLANNING: Day 0 gate

## Goal
Deliver the complete, internally consistent, grilled documentation set derived from the approved PRD, before any application code.

## Subtickets

### Subticket 1 - Core engineering docs
- [ ] SPEC.md: behavioral contracts for FR-01 to FR-26, data model, API, LLM layer, guardrails, money, evaluation, configuration, coding standards.
- [ ] ARCHITECTURE.md: component map, boundaries and import rules, data flow, deployment view, review checklist.
- [ ] SYSTEM_DESIGN.md: ER and seven sequence diagrams as Mermaid (ED-35), traceability table.
- [ ] PLANNING.md: phase gates, breakdown, DoD, risks.
- [ ] ENGINEERING_DECISIONS.md: ED-01 to ED-36 with rationale.
- [ ] MUST_DO_CHECKS.md: standing instructions and gates.
- [ ] TASKS.md and docs/tickets/v1/ with 100 percent task to ticket coverage.
- [ ] TRACEABILITY_MATRIX.md, RUNBOOK.md, CHANGELOG.md, index.md.

### Subticket 2 - Identity and house rules
- [ ] AGENTS.md and CLAUDE.md identical (U-13), checked by the e2e gate.
- [ ] README.md scaffolded for Day 0 state, updated per phase.
- [ ] mkdocs.yml with material theme and Mermaid superfences (U-12).
- [ ] AI_TOOLING.md kept current (U-20).
- [ ] Style gates: no em dashes, no en dashes, no semicolons in prose docs.
- [ ] Public-ready scan: zero engagement references in files and history (U-19).

### Subticket 3 - Independent grills
- [ ] At least two fresh review passes on the doc set (alignment vs PRD, consistency and style), findings fixed before approval.

## Out of scope
- Companion deliverables (SCALING, CODE_REVIEW, TEAM_PLAN, CLIENT_UPDATE, POSTMORTEM): Day 3 tickets (t-v1-companion).
- Application code of any kind.

## Edge cases
- Locked docs require the product owner's explicit instruction per file. This phase was explicitly commissioned by the product owner.

## Verification
- [ ] Contents lists match headings in every doc.
- [ ] Every FR, U mandate, EC range, and ED referenced by the tickets exists.
- [ ] mkdocs build --strict passes once mkdocs.yml and deps land (t-v1-tooling).

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Product owner approval of the doc set recorded
- [ ] No code written
