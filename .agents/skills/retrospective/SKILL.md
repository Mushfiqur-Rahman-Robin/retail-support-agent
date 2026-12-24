---
name: retrospective
description: Maintain RETRO.md by capturing learnings after each iteration, bug fix, implementation, and release. Use when a task/iteration/bug fix completes, so recurring mistakes become action items and rules instead of being repeated.
license: MIT
---

# Skill: Retrospective

## Purpose
Every iteration, bug fix, and release produces evidence — what worked, what broke, what surprised us, what was reworked. If that evidence is not captured, the same mistakes get repeated and the same insights get rediscovered. This skill maintains **`RETRO.md`** at the project root: a dated, honest record of learnings and the action items that follow from them.

The retrospective exists to turn experience into rules. A lesson that is written down but never acted on is just a diary. A lesson that becomes an **action item**, a **new check in `e2e_implementation_verification.sh`**, or a **tighter rule in a skill** is process improvement.

---

## When to Use

- After **every implementation iteration** or ticket completes
- After **every bug fix** (especially after finding a root cause)
- After a release or deployment, successful or not
- When the `e2e_verification` gate surfaces warnings or a failure
- Whenever the same mistake appears a second time (that is a pattern, not an accident)
- Before starting a large new phase (review the open action items first)

---

## Process

### Step 1 — Collect the facts
List what actually happened in the scope being reviewed:
- Tickets/subtickets completed and reopened
- Bugs found, root causes, and fixes
- Gate failures or warnings (from `e2e_implementation_verification.sh`, `quality-gates`, `verify-alignment`)
- Reworks, surprises, and estimates vs. reality

### Step 2 — Categorize
Group the facts into three buckets:
- **What went well** — repeat it, make it a habit or a template
- **What went wrong** — understand *why*, not just what
- **What was learned** — the transferable insight (technique, tool, domain fact)

### Step 3 — Root-cause recurring problems
For anything that went wrong, ask "why" repeatedly until you reach the cause. A symptom log is not a retrospective. If the root cause is a missing rule or check, that is the most valuable finding.

### Step 4 — Write action items
Every *what went wrong* and *what was learned* that implies a change becomes a checkboxed action item with an owner and a status. Unactionable complaints stay out.

### Step 5 — Feed learnings back into the rules
The highest-value loop:
- A recurring mistake → add a deterministic check to `e2e_implementation_verification.sh`
- A repeated design error → tighten the relevant `SKILL.md`
- A new technique → note it in the appropriate skill or `RETRO.md` "learned" section
- Update `AGENTS.md` wiring if the workflow itself needs a change

---

## RETRO.md Format

Append a new entry per review. Keep entries honest and concise; do not delete history.

```markdown
# RETRO

## 2026-09-12 — Iteration: <ticket/phase name>

### Context
<What was being done; the scope of this retrospective.>

### What went well
- <repeat this>

### What went wrong
- <symptom> — root cause: <why it happened>

### Lessons learned
- <transferable insight>

### Action items
- [ ] <action> (owner: <name>) — from: <issue it addresses>
- [ ] <action> (owner: <name>) — from: <issue it addresses>

### Patterns
- <recurring theme across entries, if any; link to earlier entries>
```

Rules for the file:
- Newest entry at the **top** (append under the `# RETRO` heading) so the latest is seen first.
- Every entry has a date and a scope label.
- Action items carry an owner and are checked off only when actually done.
- Do **not** delete old entries — patterns emerge across history.
- Mention the skill/check that was added or changed as a result of a lesson.

---

## Verification (Before Declaring the Retro Done)

- [ ] The entry records what went well, what went wrong, and lessons learned
- [ ] Every failure has a root cause, not just a symptom
- [ ] Every action item has an owner and a status
- [ ] Recurring problems were fed back into a skill, a check, or a documented rule
- [ ] The date and scope are present and the entry is honest (including failures)
- [ ] No old entries were deleted

---

## Common Mistakes

- **Skipping it** because the change was "small" — small changes are where habits form.
- **Diary entries** with no action items — nothing changes as a result.
- **Sugar-coating** — a retrospective that hides failures produces no learning.
- **Logging symptoms** instead of root causes — the mistake will recur.
- **Never revisiting action items** — open items are future debt; close or explicitly defer them.
- **Repeating the same lesson twice** — the second occurrence must become a rule or a check, or the retrospective has failed.

---

## Related Skills

- `e2e-verification` — the gate whose warnings/failures feed this skill; also the place to add new checks from recurring lessons.
- `verify-alignment`, `quality-gates` — the reviews whose findings should land in `RETRO.md`.
- `task-decomposition` — ticket/subticket completion triggers a retrospective entry.
- `best-practice-advocate` — the architectural grill whose verdicts inform what to capture.
