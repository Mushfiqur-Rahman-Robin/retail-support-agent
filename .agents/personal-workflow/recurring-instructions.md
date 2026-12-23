# Recurring Instructions

---

1. **"Don't break anything"** - the most repeated demand: "do not break anything. do not break any working code. We need to be very careful that it does not break any design."
2. **"100% aligned"** - with PRD / SPEC / client requirement / docs: "loop over everything in PRD and check alignment."
3. **"Grill / harsh critique / regrill / recheck"** - "when grilling you grill as the most harsh critique"; "recheck at least 5 times so that I do not miss anything."
4. **"Rock solid / no hacks / no fake improvements / no hallucination"** - "I don't want any hacks either. I don't want anything fake improvement. everything has to be rock solid."
5. **"100% tested / all tests must pass"** - "we need to make sure that the changes are test driven"; coverage gates (≥80%, core ≥85%).
6. **"Documentation up to date"** - "everything has to be well maintained, well tested, well documented, well commented."
7. **"Best practices"** - "address those issues. do necessary fixes. align everything with SPEC.md. do best engineering practices."
8. **"Don't go beyond scope / don't deviate"** - "stay inside current TASKS.md week, don't build ahead."
9. **"Don't push" / push discipline** - "don't push to github. enforce this in AGENTS.md level as well." Push only when asked.
10. **Casual safety language** - "please make sure I don't fuck up anything"; "I don't want anything to fuck up."
11. **"Cover everything / nothing missed"** - "make sure to cover everything properly"; "I don't want to procastinate, I want to make it 100% perfect."
12. **"Follow coding-rules"** - "make sure to follow and use all coding-rules skills."
13. **"No secrets leaked"** - "ensure that .env.example is not licking any credentials."
14. **"Update MUST_DO"** - "I cannot keep typing the same thing again and again"; "I don't have the energy to type the same shit again and again."
15. **Git/commit style asks** - "prepare me a proper git commit message"; "push to github with proper commit message. make multiple commits if needed"; "change on dev and then merge to main."
16. **Stakes / priority framing** - states why the work matters to set care level; the same grill/no-break controls still apply. Example: "this is an extremely important project for me."
17. **Audience-appropriate framing** - states who the artifact is for and what must stay out of it. Example: committed artifacts stay professional and self-contained; local-only notes stay out of git.
18. **Explain-back / learning register** - asks for the work explained back in plain language with terms, rationale, and likely questions. Example: "help me understand this project. what was asked for in the PRD, what has been done in the codebase, the rationale"; "please make the language easier."
19. **Session recall + re-verify** - opens new sessions by pointing at the last session's final message and requiring its claims to be re-verified before building on them, and keeps sessions alive across days/weeks with short continuation nudges. Examples: "please go through very last message of last opencode session."; "please continue".
20. **Common-ground delegation with hard overrides** - trade-off decisions are delegated to the assistant on a common-ground basis, grilled locally and globally, while hard constraints stay with the user (preserve a collaborator's code; keep only the latest image after successful deployment; freeze a finished section as-is).
21. **Independent-audit mandates for documents** - forbids trusting a self-grill for career/commercial documents and requires separate read-only auditors (fact-check, tone, rules, ATS) with fixes re-audited each round.
22. **"No em dash"** - explicit typography directive applied repo-wide and added to standing checks; "add another instruction: do not use em dash".
23. **"Use browser / check live"** - asks to browse public profiles in a real browser, inspect the live website, verify mobile/desktop responsiveness across widths, and confirm production behavior after deploy.
24. **"Do not read the key value"** - explicit secret-handling instruction repeated for every provider setup; values are used programmatically only and never printed or committed.
25. **Version docs by phase; extend v1 without breaking it** - keep current docs as v1, put later phase docs in their own version folder, and make future versions extend rather than rewrite.
26. **"Avoid vendor lock-in"** - prefer portable, swappable integrations; do not make project correctness depend on one vendor, proprietary runtime, or agent-specific tool bridge; keep external services behind thin adapters or plain config/CLI steps.
