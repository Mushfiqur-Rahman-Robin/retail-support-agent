# Guardrails

---

1. **Never break working code** - "it is utmost priority that we do not break anything."
2. **Never break the production server** - "I do not want to touch anything or make any fatal changes inside that server now."
3. **Never touch off-limits infrastructure or config** - e.g., a server-level nginx config ("please do not mess with nginx config. keep them as before."). In-repo, container-scoped config changes are fine.
4. **Main branch is sacred** - keep it clean; remove accidental branches; explicit merges only.
5. **Real improvements only** - no hacks, no fake improvements; prove real gains.
6. **No secret leakage ever** - .env gitignored, .env.example placeholders only, mask secrets, secret scans green, verify `git log --all -- .env` is empty.
7. **100% alignment with the source of truth** - never deviate from PRD/SPEC/client requirement; don't go beyond scope.
8. **AI-locked docs untouched** - SPEC, ARCHITECTURE, SYSTEM_DESIGN, PRD unless explicitly instructed; TASK.md is tick-only.
9. **Don't push unless asked** - "'don't push' overrides everything."
10. **Tests and docs are part of done** - coverage gates, lint clean, docs updated in the same change.
11. **Honesty** - report honest gaps, don't tick unverified items, don't declare "perfect" without verification, self-flag mistakes.
12. **Careful with destructive actions** - ask before removing volumes, branches, history, system services; never break your system's package managers (e.g., conda); uninstall packages only when proven safe.
13. **Protect project-specific invariants** - e.g., LLM cost-tracking logic, observability layering (logs vs. tracing), canonical schema/ER alignment, soft deletes. Identify and preserve each project's invariants.
14. **Be extremely careful around production/deploy** - prove safety (nginx -t, docker builds, live checks) before push/merge.
15. **Token/budget discipline** - trial runs on small row limits; log token counts.
16. **Persist instructions** - update MUST_DO_CHECKS.md whenever a new repeated instruction appears; keep AGENTS.md in sync.
17. **Audience-appropriate framing** - committed artifacts present the work on its own professional terms; never leak out-of-band context or internal process jargon into code, docs, comments, commits, or checks.
18. **Never fake a gate** - no suppression tricks, weakened thresholds, excluded/stale tests cited as verified, or fabricated success/scores to force green; prove gates by re-execution against current artifacts.
19. **Isolate on shared infrastructure** - when environments share a host, scope config by site/project, prove neighbours untouched after any cleanup, and reconcile a collaborator's work instead of deleting it.
20. **The shipped artifact is the unit of verification** - rebuild every format from its single source on any change, sweep for stale values everywhere, and prove the exact shipped set runs standalone; never trust a workspace copy or an earlier tick.
21. **Never read, print, or expose secrets - pipe them programmatically.** Work from key names only even when wiring external services; pass values from secret files straight into platform configuration without printing; keep secret files untracked, placeholders inert (empty, not fake values that activate broken integrations), scan tracked files and full history, and rotate first on suspected exposure.
22. **Locked docs stay locked unless the user explicitly authorizes the exact change.** When implementation diverges from a locked spec/architecture/requirement doc, stop and ask; if authorized, record the delta in a decision record; never silently edit locked docs.
23. **Never fake-tick owner, preview, or deployment gates.** Owner decisions, sign-offs, preview evidence, live performance targets, and production deploys stay visibly unticked with named gaps until real evidence exists; correct status overclaims when audits find them.
24. **Verify external-service mutations and clean up carefully.** Provider CLIs and integrations can change local files, production data, or deployments; inspect state, back up first, verify live behavior, remove obsolete artifacts only after confirming the current production path, and preserve rollback copies until the real-use window passes.
25. **Avoid vendor and tool lock-in.** Do not make project correctness depend on a single vendor, proprietary runtime, or agent-specific integration bridge; keep integrations behind portable adapters or documented config/CLI steps and prefer open, swappable components.
