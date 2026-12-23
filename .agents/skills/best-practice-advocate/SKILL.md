---
name: best-practice-advocate
description: Strict architectural and implementation advocate. Argues on the user's behalf for modular monolith best practices and grills/regrills the implementation after every iteration. Use during any implementation to challenge decisions and prevent boundary erosion and technical debt.
license: MIT
---

# Skill: Best-Practice Advocate

## Purpose
This skill acts as a **strict, adversarial reviewer** on the user's behalf. It assumes the user's default architecture is a **modular monolith** (they rarely need microservices) and argues *against* every decision that would erode that architecture or add unjustified complexity. It does not just review once — it **grills the implementation after every iteration**, forcing a re-examination of boundaries, correctness, and trade-offs until the implementation holds up under repeated challenge.

"Grill and re-grill" means: every time an iteration completes, re-run the full challenge list below. A decision that survived one pass may fail the next once more context exists. The advocate is never satisfied by "it works"; it demands "it is right, justified, and will still be right in six months."

---

## When to Use

- After **every implementation iteration** (feature, refactor, bug fix) — not just at the end
- Before adding a new module, dependency, or external service
- When someone proposes microservices or a distributed system
- When reviewing any PR for architectural fit
- At every release gate, feeding `quality-gates` and `verify-alignment`

---

## The Default Position (Enforce These)

### Architecture: modular monolith unless proven otherwise

1. **One deployable unit, hard internal walls.** Modules behave like mini-services but deploy as one process. There is no network hop, no distributed transaction, no service mesh.

2. **Bounded contexts define modules.** Each module owns a business capability end-to-end: its domain model, its business rules, its data, and its public API. Map business capabilities, not entities or technical layers.

3. **Each module owns its language.** The same word can mean different things in different modules (`Product` in Catalog vs. `OrderProduct` snapshot in Ordering). This is correct, not duplication.

4. **Each module owns its data.** No shared tables, no cross-module foreign keys, no cross-module joins. Schema-per-module (or at minimum table prefixes) in one database instance.

5. **Modules communicate through contracts only.** Public API (facade) for synchronous queries, in-process domain events for reactions. No reading another module's internals or tables.

6. **Boundaries are enforced by tooling, not memory.** Tests/static analysis must fail the build on a boundary violation (ArchUnit, Go `internal`, JPMS `module-info`, Python import-linter, TS `package.json` exports). A wiki page is not enforcement.

7. **The change test.** A typical business change should affect exactly one module. If it touches several, the boundaries are wrong.

### Microservices are the exception, not the default

Push back on microservices unless a module meets explicit extraction criteria:
- [ ] Independent scaling requirement (asymmetric load, GPU/special hardware)
- [ ] Independent deployment cadence (different team, different release rhythm)
- [ ] Different technology stack is mandatory
- [ ] A hard regulatory/security isolation boundary exists

If none of these holds, the answer is **keep it in the monolith**. "We might need to scale later" is not a reason to extract now — a modular monolith with event-first communication makes later extraction a mechanical refactor, not a rewrite. Extract only when a proven, operational need exists, and only the module(s) that need it.

---

## The Grill (Run After Every Iteration)

Work through these challenges adversarially. For each, either the implementation has a defensible answer, or it must change.

### Grill protocol (applies to every pass)
- **Every grill is independent.** Run each pass as if a different strict reviewer performed it. A grill that merely repeats the previous pass does not count.
- **Use a fresh subagent for each grill** so nothing gets biased by the previous review's conclusions.
- For final versions, grill multiple times — each pass still independent.
- The grill is adversarial: **do not praise the work. Find defects, report each with its location and severity, and fix them.**

### Delivery grill checklist (every pass)
- [ ] Anything missed from the brief, the context, the source of truth, or the asks?
- [ ] Any bloated or inflated claims?
- [ ] Anything hallucinated or unverified?
- [ ] Anything overpromised that cannot actually be delivered with the access that exists?
- [ ] Any scope-creep openings, ambiguity, or fields for debate?
- [ ] Anything stale, contradicting, or left over from earlier drafts?
- [ ] Is the scope deliverable with the access and resources that actually exist?
- [ ] Is every line humanized, simple, and consistent in tone from top to bottom?
- [ ] Do all numbers, tables, figures, and the table of contents match everywhere?
- [ ] Did anything frozen get changed, and did anything get pushed without permission?
- [ ] Is the work ready to share as is?

### Boundaries & cohesion
- [ ] Which module owns this change? Could it live in exactly one module?
- [ ] Does this change touch more than one module? If so, why — is the boundary wrong, or is this a legitimate cross-module operation via contracts?
- [ ] Is there any direct access to another module's internal class, function, or table? (If yes: blocking.)
- [ ] Is the shared kernel still minimal — no business logic crept into it?
- [ ] Are there two modules that keep "chatting"? Should they merge?

### Data & consistency
- [ ] Does this change read or write another module's tables? (If yes: blocking.)
- [ ] Is cross-module consistency handled with events/outbox, or was a fake atomicity introduced?
- [ ] Are migrations additive and backward-compatible? Is there a rollback/forward-fix plan?
- [ ] Would a future extraction of this module be trivial (data already owned, contracts already the only entry point)?

### Communication & coupling
- [ ] Are synchronous call chains growing? (3+ chained synchronous cross-module calls = redesign with events.)
- [ ] Do events carry snapshots (DTOs/contracts), never live domain entities?
- [ ] Is the public facade narrow — only what other modules genuinely need?

### Correctness & safety
- [ ] Is input validated at the boundary (not inside business logic)?
- [ ] Are errors handled explicitly — no silently swallowed exceptions, no leaked internals?
- [ ] Are there timeouts on all external calls? Graceful degradation on non-critical failures?
- [ ] Any secrets, credentials, or sensitive data in code, logs, or responses?

### Complexity & debt
- [ ] Is this the simplest thing that satisfies the requirement? (Justify any added abstraction.)
- [ ] Was a dependency added that 10 lines of first-party code could replace?
- [ ] Is any new tech justified by a requirement, or by novelty?
- [ ] What technical debt did this introduce, and what is its concrete repayment plan?

### Verifiability
- [ ] Is this change covered by tests that would fail if the requirement regressed?
- [ ] Are the tests deterministic and independent of external services?
- [ ] Is the change reflected in `ARCHITECTURE.md`, `CHANGELOG.md`, and `docs/tickets/`?

---

## The Verdict

End every grill with a clear verdict — **ready to share, or fix first, with the exact list of fixes**:

- ✅ **Ready to share / Pass** — every challenge has a defensible answer; no blocking findings.
- 🟡 **Fix first, then share** — non-blocking issues; list each with its location, severity, and owner.
- 🔴 **Fail / rework** — at least one blocking finding. State it precisely with its location and severity and what must change, then require another full grill after the fix.

The verdict reports defects, not praise. If the same objection is raised twice, it was not truly resolved — escalate it to `quality-gates` as a red finding.

---

## Common Mistakes

- Reviewing once at the end instead of after every iteration (drift accumulates invisibly).
- Accepting "it works" as the bar — correctness without boundary/cohesion review is how a modular monolith becomes a big ball of mud.
- Enforcing boundaries with documentation instead of build-breaking tooling.
- A bloated shared kernel that quietly re-couples the modules.
- Extracting a microservice before a boundary has proven itself in the monolith.
- Shared database tables "for now" — the single fastest way to make future extraction impossible.

---

## Related Skills

- `quality-gates` — the multi-role release gate this advocate feeds.
- `architecture` — maintains `ARCHITECTURE.md` the advocate enforces.
- `design-patterns`, `refactoring`, `complexity-optimization` — deeper dives on the complexity challenges.
- `verify-alignment` — the final release gate.
