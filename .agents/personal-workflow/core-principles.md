# Core Principles

---

1. **Documents-first, code-second.** SPEC.md / AGENTS.md / TASK.md / SYSTEM_DESIGN.md must be "rock solid" and "100% aligned" BEFORE any code. "let's at first make a purely solid plan. then we will code."
2. **PRD/specs are the source of truth.** Docs that are AI-locked (SPEC, ARCHITECTURE, SYSTEM_DESIGN, PRD) are never touched without explicit instruction; TASK.md contents are tick-only.
3. **Everything must be verified, not assumed.** No hallucination. Verify against actual files, model metadata, reference code, and real terminal output. Flag unresolvable items honestly as blocking gaps.
4. **Real improvements, never fake ones.** Hacky "improvements" that don't survive real use (e.g., pre-rendering content that the framework immediately replaces) are rejected. "I need to actually see real improvements."
5. **Tests and docs are part of "done".** A change isn't finished until tests pass, coverage gates are met, lint is clean, and documentation is updated in the same change.
6. **Test-driven changes.** "we need to make sure that the changes are test driven."
7. **Grill yourself before presenting.** Produce finding lists, close all gaps, then re-verify. Be "harshly self-critical" rather than declaring "perfect".
8. **Honesty > optimism.** Report honest gaps; tick only with evidence; remove deferred items; self-flag mistakes.
9. **Branch and push discipline.** Feature branch → dev → main with proper conventional commits; main branch is sacred; push only when asked.
10. **Don't deviate from scope.** Stay inside the current TASK.md week; don't build ahead; avoid over-engineering.
11. **Security sensitivity.** No secret leakage ever; .env.example placeholders only; mask secrets; secret scans green.
12. **Perfectionism with momentum.** Wants 100% thoroughness but also expects "continue" progress rather than stalls.
13. **Live verification matters.** Beyond unit tests: docker compose up, real pipeline runs on limited data, live curl/ssh checks into production.
14. **Token/budget consciousness.** Trial runs on small row limits before full runs; log token counts per run.
15. **Gate docs before code.** For high-stakes work, complete the doc set (SPEC, ARCHITECTURE, SYSTEM_DESIGN, PLANNING, TASKS) and pass an explicit alignment gate before implementation.
16. **Respect the source-of-truth hierarchy with explicit overrides.** The requirement/source wins over derived docs unless a named decision record says otherwise; process templates supply tooling conventions only, never product logic.
17. **Preserve output contracts.** Scores, schemas, determinism, and interface boundaries are never weakened silently.
18. **Tick only with evidence; keep blocked items visibly unticked.** TASKS/ticket ticks require file/commit/test evidence; items blocked by sign-off, access, or external dependencies stay honestly unticked even when code gates are green.
19. **Re-verify prior-session claims; recall before building.** A pasted summary from a previous session is a claim, not evidence: re-run, re-read, or query live state before building on it.
20. **Re-audit every merge union.** Merges can resurrect fixed defects (stale code, reverted pins, fixed issues), so each merged tree gets the same gate pass as the branches entering it.
21. **Make gates runnable, not just written.** Standing rules graduate from prose checklists into executable artifacts — gate scripts, coverage/ticket checks, standalone shipped-set runs — so compliance is executed, not remembered.
22. **Production verification is part of done.** After deploy, verify the live URL, security/canonical headers, health and API flows, deployment policy, and mobile/desktop browser checks; report environmental gaps honestly instead of hiding or faking them.
23. **Version the docs by phase so later work extends without breaking.** Keep each approved baseline immutable under its phase folder and state that future phases extend rather than rewrite it.
24. **Platform portability and no vendor lock-in as an executable contract.** Keep every external service, SDK, and agent/tool integration behind thin adapter boundaries or plain configuration/CLI steps so swaps are configuration-only; avoid proprietary hooks that tie the project to one vendor or runtime; enforce the boundary in lint/CI/e2e checks and test against real portability targets.
