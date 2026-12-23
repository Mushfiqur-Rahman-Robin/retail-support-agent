---
name: e2e-verification
description: End-to-end implementation verification. Run e2e_implementation_verification.sh to enforce every coding rule and personal-workflow rule (specs, tickets, lint, type, tests, security, secrets, docs, git, retro) before declaring work done. Use after any implementation, before merge/release, and to wire the rules into AGENTS.md.
license: MIT
---

# Skill: End-to-End Implementation Verification

## Purpose
Individual skills cover individual concerns. This skill is the **umbrella gate** that enforces *all* of them in one deterministic pass, via the `e2e_implementation_verification.sh` script. It turns "I think I did everything" into "the script says every gate is green, with evidence."

It has two parts:

1. **The script** — `e2e_implementation_verification.sh`, a language-agnostic bash checker that runs local, deterministic checks and **maps each check to the skill that governs it**. It fails the build on any blocking violation.
2. **The `AGENTS.md` wiring** — the script is not useful unless it is *always* run. The target project's `AGENTS.md` must mandate it (see "Enforcement in the target project's AGENTS.md").

**Script location:** the script lives at the root of this rules repository (`coding-rules/e2e_implementation_verification.sh`). It is the shared gate for every project that consumes these rules: copy it into each project (and commit it there) so it ships with the codebase and can run in CI.

---

## When to Use

- After **every** implementation iteration, before marking a task done
- Before commit, merge, or release (run alongside `verify-alignment` and `quality-gates`)
- In CI, as a required status check (the script is CI-safe: non-zero exit on failure)
- Whenever you add a new coding rule or workflow rule — add a corresponding check to the script

---

## How to Run

```bash
# from the rules repo root
./e2e_implementation_verification.sh

# from any project root (after copying the script in)
./e2e_implementation_verification.sh

# or, from anywhere, pointing at the project root
/path/to/e2e_implementation_verification.sh /path/to/project
```

Exit codes:
- `0` — all checks pass (green) or only non-blocking warnings
- `1` — at least one blocking check failed (red)
- `2` — usage error (bad project root)
- Skips (gray) are checks that do not apply (e.g. no Python project), never treated as failure.

---

## What the Script Enforces

Every check prints the skill that governs it. The full mapping (sections A–L of the script):

### A. Personal-workflow files
- [ ] `AGENTS.md` present (the target project's workflow contract)
- [ ] `SPEC.md`, `PRD.md`, `ARCHITECTURE.md`, `CHANGELOG.md` present
- [ ] Task list present: `TASKS.md` / `TASK.md`

### B. Ticket coverage (`task-decomposition`)
- [ ] `docs/tickets/` exists and has a `README.md` coverage map
- [ ] Every task in `TASKS.md` has a ticket file (nothing skipped)
- [ ] No unchecked subticket boxes left in `docs/tickets/*.md` (work is not done until all subtickets are checked)

### C. Code hygiene (`framework-best-practices`, `dead-code-removal`, `logging-and-tracing`)
- [ ] No `DEBUG = True` / `debug: true` in committed code
- [ ] No `TODO`/`FIXME`/`XXX`/`HACK` markers (tracked or removed)
- [ ] No bare `print()` (Python) / `console.log()` (JS) — use a structured logger

### D. Error handling (`error-handling`)
- [ ] No bare `except:` clauses (blocking) or `except: pass` (warning)
- [ ] HTTP calls (`requests.*`) carry an explicit `timeout=`

### E. Security & config (`security-auditer`, `config-management`, `deployment`)
- [ ] No hardcoded secrets (keys, tokens, passwords, private keys) in tracked files
- [ ] No `.env` / `.env.local` / `.env.prod` committed
- [ ] `.env.example` documents required environment variables (warning if missing)

### F. Language & tooling (`framework-best-practices`, `type-safety`, `test-runner`, `dependency-stability`)
- [ ] Lint: `ruff` (Python), `eslint` (JS/TS)
- [ ] Type: `mypy`/`pyright` (Python), `tsc --noEmit` (TS)
- [ ] Tests: `pytest` (Python), `jest`/`vitest` (JS)
- [ ] Audit: `pip-audit` (Python), `npm audit` (JS) — fail on critical/high

### G. Dependency stability (`dependency-stability`)
- [ ] A lock file exists and is committed (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `poetry.lock`, `uv.lock`, `Pipfile.lock`, `requirements.lock`)

### H. Database migrations (`database-management`)
- [ ] Migration tooling/directory present for Python projects (Alembic/Django)

### I. Dockerfile (`dockerfile-optimization`)
- [ ] Base image is pinned (no `:latest`), multi-stage, runs as a non-root `USER`

### J. Documentation (`documentation-writer`)
- [ ] `README.md` present

### K. Changelog (`changelog-maintainer`)
- [ ] `CHANGELOG.md` has an `[Unreleased]` section for user-facing changes

### L. Git (`git-conventions`)
- [ ] Working tree clean (warning if not)
- [ ] Last commit subject is not a draft (`wip`/`tmp`) and is under 72 chars

### M. Retrospective (`retrospective`)
- [ ] `RETRO.md` exists with dated entries (warning if missing)
- [ ] No open action items left without owner/closure (warning if open items exist)

### N. Lighthouse (`lighthouse-gates`)
- [ ] Runs when `LIGHTHOUSE_URL` is set (skips otherwise) — audits both mobile (default) and desktop (`--preset=desktop`)
- [ ] Performance, Accessibility, Best Practices, and SEO **≥ 95** on both form factors (override with `LIGHTHOUSE_MIN_SCORE`)

---

## Enforcement in the target project's AGENTS.md

`AGENTS.md` lives in **each consuming project** (not in this rules library). It must include a binding rule that mandates the script. Minimal wording:

```markdown
## End-to-End Verification (MANDATORY)

Before ANY task is marked done, committed, merged, or released, run:

    ./e2e_implementation_verification.sh

A non-zero exit code is a BLOCKING failure. Do not proceed until every check
is green or explicitly skipped with a justified reason. Re-run after every fix.
```

Add a corresponding CI workflow so the same gate runs on every PR:

```yaml
name: e2e-verification
on: [pull_request]
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: ./e2e_implementation_verification.sh
```

---

## Maintaining the Script

The script is a living gate. When you add a coding rule or workflow rule:

1. Add the rule to the relevant `SKILL.md`.
2. Add a deterministic check to `e2e_implementation_verification.sh` (the canonical copy at the rules repo root).
3. Run the script to confirm the new check fires correctly (pass and fail cases).
4. Copy the updated script into the consuming projects / PRs that use it.

Rules that cannot be expressed as a script check (e.g. "follow modular monolith boundaries") are still enforced — by `best-practice-advocate` and `quality-gates` — but the script covers everything that *can* be automated, so the human/agent review focuses on what cannot.

---

## Verdict

The script prints a summary table and exits with an overall status. Treat any 🔴 as blocking. Do **not** "fix the script to pass" by weakening or skipping a check — that defeats the gate. If a check is genuinely inapplicable, mark it `skip` with a reason in the script, not silently.

---

## Common Mistakes

- Running the script once and never wiring it into the project's `AGENTS.md` or CI — the gate must be *automatic*, not remembered.
- Silently disabling a failing check instead of fixing the underlying issue.
- Letting the script pass with red checks because the exit code was ignored.
- Not re-running after a fix ("I already ran it earlier").
- Treating a `skip` as evidence of correctness — it is evidence the check does not apply, nothing more.
- Forgetting to copy the updated script into consuming projects (it must ship with each codebase and run in CI).

---

## Related Skills

- `verify-alignment`, `quality-gates`, `best-practice-advocate` — the judgment-based gates this script automates around.
- `task-decomposition` — the ticket coverage this script cross-checks.
- `retrospective` — consumes the warnings/failures this script surfaces.
- `lighthouse-gates` — the Lighthouse 95+ gate this script runs (section N).
- `security-auditer`, `test-runner`, `ci-remediation` — the underlying checks.
