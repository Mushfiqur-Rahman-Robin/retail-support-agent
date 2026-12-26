# t-v1-docs: Documentation set (DOCS-1)

Phase: Day 0 (complete)

## Source
- PRD: doc set commitment (Section 5.1), delivery outline Day 0 (Section 16)
- PLANNING: Day 0 gate

## Goal
Deliver the complete, internally consistent, grilled documentation set derived from the approved PRD, before any application code.

## Subtickets

### Subticket 1 - Core engineering docs
- [x] SPEC.md: behavioral contracts for FR-01 to FR-26, data model, API, LLM layer, guardrails, money, evaluation, configuration, coding standards.
- [x] ARCHITECTURE.md: component map, boundaries and import rules, data flow, deployment view, review checklist.
- [x] SYSTEM_DESIGN.md: ER and seven sequence diagrams as Mermaid (ED-35), traceability table. Diagram sources committed under docs/assets/.
- [x] PLANNING.md: phase gates, breakdown, DoD, risks. Day 2, Day 3 up to owner gates and bonus phases marked complete on 2026-12-26 by product owner instruction.
- [x] ENGINEERING_DECISIONS.md: ED-01 to ED-67 with rationale, including ED-55 credential rotation, ED-56 single .env, ED-57 error rate semantics, ED-58 UI refresh, ED-59 UI v2 completeness and freshness, ED-60 dark mode, mobile polish and visual README, ED-61 production interface access gate, media UI and matrix green polish, ED-62 multimodal inputs, media caps and Bangladeshi Bangla prompts, ED-63 OpenRouter primary with Gemini fallback vision and speech media chain, ED-64 Gemini Transcribe 1 voice fallback and media cost accounting, ED-65 persisted event message types plus photo wording later hardened by ED-67, ED-66 advisory photo reply wording alignment plus the U-19 history owner decision, and ED-67 hard damage photo gate for Aurora damaged item refunds per the client data pack.
- [x] MUST_DO_CHECKS.md: standing instructions and gates.
- [x] TASKS.md and docs/tickets/v1/ with 100 percent task to ticket coverage (34 tickets including t-v1-retro, t-v1-alignment-closeout and t-v1-photo-gate-hardening, verified by the e2e gate).
- [x] TRACEABILITY_MATRIX.md, RUNBOOK.md, CHANGELOG.md, index.md.

### Subticket 2 - Identity and house rules
- [x] AGENTS.md and CLAUDE.md identical (U-13), checked by the e2e gate. Evidence: files under docs/, commit e43796d and the grill-fix commits in this phase.
- [x] README.md scaffolded for Day 0 state, updated per phase.
- [x] mkdocs.yml with material theme and Mermaid superfences (U-12).
- [x] AI_TOOLING.md kept current (U-20) through LLM-1, LOOK-1, OBS-1 and the Day 1 completion audit.
- [x] Style gates: no em dashes, no en dashes, no semicolons in prose docs. Evidence: e2e gate PASS on all three checks.
- [x] Public-ready scan: tracked files have zero engagement references and pass the e2e gate (U-19). Git history still contains the phrase removed from docs/tickets/v1/README.md in ancestor commits aaf5547 and 0948da4. Product owner decided on 2026-12-26 to keep the existing history as is without a rewrite, accepted and recorded in ED-66.

### Subticket 3 - Independent grills
- [x] Three fresh review passes run (requirements alignment, cross document consistency, style and public readiness): 73 findings total, all applied in this phase's commits.

## Out of scope
- Companion deliverables (SCALING, CODE_REVIEW, TEAM_PLAN, RELEASE_NOTES, POSTMORTEM): Day 3 tickets (t-v1-companion).
- Application code of any kind.

## Edge cases
- Locked docs require the product owner's explicit instruction per file. This phase was explicitly commissioned by the product owner.

## Verification
- [x] Contents lists match headings in every doc. Evidence: style grill table and heading audit passed after fixes.
- [x] Every FR, U mandate, EC range, and ED referenced by the tickets exists. Evidence: alignment grill pass after the FR renumbering fix.
- [x] mkdocs build --strict passes once mkdocs.yml and deps land (t-v1-tooling). Evidence: local run, Documentation built in 1.24 seconds.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Product owner approval of the doc set recorded. Evidence: owner approved Day 1 to 3 in session on 2026-12-24 and moved the bonus backlog in scope.
- [x] No code written
