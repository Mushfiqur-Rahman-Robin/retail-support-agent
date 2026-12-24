---
name: task-decomposition
description: Decompose high-level tasks into tickets and subtickets. Use when a project has SPEC.md, PRD.md, or TASKS.md/TASK.md and needs docs/tickets/*.md files with checkboxed subtickets that are 100% aligned to requirements with nothing skipped.
license: MIT
---

# Skill: Task Decomposition

## Purpose
Turn coarse, high-level tasks (from `TASKS.md` / `TASK.md`) into **tickets** and **subtickets**. Each task becomes a **ticket** — a Markdown file under `docs/tickets/`. Inside the ticket, the work is broken into **subtickets**: detailed, checkboxed, atomic units of work. Every subticket traces back to a concrete requirement in `SPEC.md` and `PRD.md`, so nothing is guessed, skipped, or invented.

```
TASKS.md task  ──►  ticket  (docs/tickets/<ticket-id>.md)
                        │
                        └─►  subtickets  (the checkboxed work items inside the ticket)
```

This skill exists because underspecified tasks are the root cause of "done but not done": the work drifts from the spec, edge cases get missed, and verification becomes subjective. Decomposition forces the ambiguity out *before* implementation starts.

---

## When to Use

- After `SPEC.md` and `PRD.md` are written and `TASKS.md` / `TASK.md` exists
- Before starting implementation of any task
- Whenever a new task is added to `TASKS.md` (re-run to regenerate/append tickets)
- Whenever `SPEC.md` or `PRD.md` changes (re-run to re-sync tickets)

---

## Inputs (Required)

| File | Role |
|---|---|
| `SPEC.md` | The authoritative technical specification: contracts, data models, endpoints, constraints |
| `PRD.md` | The product requirements: user stories, acceptance criteria, scope, priorities |
| `TASKS.md` / `TASK.md` | The coarse task list that must be decomposed into tickets |

If any of these files is missing, do **not** decompose. Request the missing input first. Decomposing from an incomplete spec violates the 100%-alignment rule below.

**Challenge the brief before decomposing.** State what is actually being asked, whether it is aligned with SPEC/PRD, whether it introduces anything new, and whether it is a concern — then let the owner decide. Decomposition proceeds on the owner's answer, not on a guess.

**Locked documents stay locked.** `SPEC.md`, `PRD.md`, and `ARCHITECTURE.md` are not modified without the owner's explicit instruction. Ticket statuses are tick-only: tick a subticket solely when there is evidence, and a blocked item stays visibly unticked.

---

## Output Structure

```
docs/
└── tickets/
    ├── README.md                 # index: task -> ticket file, coverage map
    └── <ticket-id>.md            # one ticket per task, with checkboxed subtickets
```

Naming convention: `<ticket-id>.md` where `<ticket-id>` is the task's identifier from `TASKS.md` (e.g. `T-01-auth.md`, `TKT-03-payments.md`). Use a stable, kebab-case slug if the source has no explicit ID, and record the mapping in `README.md`.

---

## Alignment Rules (Non-Negotiable)

These are the "nothing can be skipped" guarantees. Every rule must hold before the decomposition is considered complete.

1. **Bijective coverage (surjective + traceable).**
   - *Surjective*: every task in `TASKS.md` maps to **at least one** ticket file. A task with no ticket file is a gap.
   - *Traceable*: every ticket cites the SPEC section(s) and PRD requirement(s) it implements, and every subticket states which requirement it satisfies. A subticket with no source requirement is an invention (scope creep) and must be removed or justified.

2. **No invented work.** A subticket must implement a requirement. "Refactor the codebase", "improve performance", or "add tests" without a SPEC/PRD anchor are disallowed unless the requirement explicitly calls for them.

3. **No dropped requirements.** Every requirement in `SPEC.md` and every acceptance criterion in `PRD.md` must be reachable from at least one subticket. Build a coverage table and flag orphaned requirements.

4. **Acceptance criteria become subtickets.** Each PRD acceptance criterion and each SPEC "must" statement becomes one or more checkboxed subtickets. If you cannot write a subticket for a requirement, the requirement is ambiguous — resolve it in the ticket notes or escalate.

5. **One unit of work per subticket.** A subticket must be a single, atomic, verifiable action ("Create the `users` table", "Return 401 when the token is expired"), not a paragraph of work.

6. **Definition of Done per ticket.** Every ticket file ends with a `## Definition of Done` block listing the objective, independent criteria that must all be true.

---

## Process

### Step 1 — Inventory the requirements
Extract every requirement from `SPEC.md` and every user story + acceptance criterion from `PRD.md`. Number them so they can be referenced (e.g. `SPEC-3.2`, `PRD-US-5`).

### Step 2 — Extract the tasks
List every task in `TASKS.md`. If tasks are vague, note the ambiguity — do not silently resolve it in a way that changes scope.

### Step 3 — Map tasks to requirements
For each task (ticket), list the SPEC/PRD items it is responsible for. This is the coverage map that goes in `docs/tickets/README.md`.

### Step 4 — Write one ticket file per task
Use the template below. Break the task into ordered steps, each step ending in checkboxed subtickets that encode the acceptance criteria.

### Step 5 — Verify alignment
Run the checks in "Verification" below. Fix gaps before declaring done.

### Step 6 — Publish the index
Write `docs/tickets/README.md` with the task → ticket → requirement coverage map.

---

## Ticket File Template

```markdown
# <Ticket ID>: <Ticket title>

## Source
- TASKS.md: `<task reference>`
- SPEC: `<section list>`
- PRD: `<user story / acceptance criteria list>`

## Goal
One to three sentences on exactly what "done" means for this ticket, in terms of the
requirement it satisfies. No implementation detail unless the spec mandates it.

## Preconditions
- [ ] <dependency: another ticket, a decision, a tool, credentials, etc.>

## Subtickets

### Subticket 1 — <verb phrase>
What to do and why. Reference the SPEC/PRD item being satisfied.

- [ ] <atomic, verifiable action>
- [ ] <atomic, verifiable action>

### Subticket 2 — <verb phrase>
...

## Out of Scope
- <explicitly excluded items, to prevent scope creep>

## Edge Cases / Notes
- <ambiguities, assumptions, and how they were resolved>

## Verification
- [ ] <how to prove this ticket works: test, command, manual check>
- [ ] <SPEC/PRD acceptance criterion restated as a check>

## Definition of Done
- [ ] All subticket checkboxes above are checked
- [ ] The acceptance criteria in <PRD/SPEC refs> are demonstrably satisfied
- [ ] No out-of-scope work was performed
```

---

## Verification (Run Before Declaring Done)

Work through this checklist for the whole `docs/tickets/` tree:

- [ ] Every task in `TASKS.md` has exactly one ticket file (no duplicates, no gaps)
- [ ] Every ticket file has a non-empty `Source` block citing SPEC and PRD
- [ ] Every PRD acceptance criterion appears as a subticket somewhere
- [ ] Every SPEC "must"/"shall" statement is covered by a subticket or a documented out-of-scope decision
- [ ] No subticket lacks a traceable requirement
- [ ] Ticked subtickets cite evidence: a file path, commit, or test path — nothing is ticked on trust
- [ ] Blocked subtickets remain visibly unticked with the blocker stated
- [ ] `docs/tickets/README.md` contains the full coverage map
- [ ] Each ticket has a `Definition of Done` with objective criteria
- [ ] No two tickets duplicate the same unit of work (merge if they do)
- [ ] Locked documents (SPEC/PRD/ARCHITECTURE) were not modified without explicit instruction

A failure on any of the above is a **blocking** finding: fix the tickets, do not proceed to implementation.

---

## Common Mistakes

- **Writing tickets from memory** instead of from the SPEC/PRD text — invents scope and misses requirements.
- **Skipping the coverage map** — then there is no proof that "nothing was skipped".
- **Vague subtickets** like "implement the feature" — impossible to verify.
- **Over-decomposing** into micro-steps that are just noise; each subticket must map to a requirement, not to a line of code.
- **Resolving ambiguity silently** — when the SPEC and PRD disagree, record the decision in `Edge Cases / Notes`, do not pick one silently.
- **Treating decomposition as a one-time step** — it must be re-run when the SPEC, PRD, or TASKS change, or drift is guaranteed.

---

## Related Skills

- `alignment-checker` — verifies the implemented code matches the spec these tickets were derived from.
- `verify-alignment` — the release gate that consumes completed tickets as evidence.
- `documentation-writer` — conventions for the Markdown files produced here.
- `retrospective` — captures the learnings from completing tickets into `RETRO.md`.
