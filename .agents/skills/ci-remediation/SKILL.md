---
name: ci-remediation
description: Diagnose and fix failing GitHub Actions workflows and resolve Dependabot issues (alerts, security updates, version updates, conflicting or failing PRs). Use when a CI run is red or a Dependabot PR/alert needs attention.
license: MIT
---

# Skill: CI Remediation

## Purpose
A red CI pipeline or a noisy Dependabot queue is a silent productivity tax. This skill turns "something is broken" into a systematic diagnosis and a fix. It covers two related areas:

1. **GitHub Actions failure tracking** — find *why* a workflow failed and fix the root cause, not the symptom.
2. **Dependabot operation** — understand the three pillars (alerts, security updates, version updates), and resolve the issues Dependabot raises without drowning in PR noise or merging breaking changes.

---

## When to Use

- A GitHub Actions workflow run is failing (red) and needs diagnosis
- A Dependabot PR fails CI, has conflicts, or is stuck
- A Dependabot alert needs triage (is it real? is it reachable? when to fix?)
- Setting up or tuning `.github/dependabot.yml` and auto-merge
- A workflow behaves differently when triggered by Dependabot vs. a human

---

# Part 1 — GitHub Actions Failure Tracking

## Step 1 — Reproduce and locate the failure

- [ ] Identify the exact step that failed (read the logs from the top of the failed job, not just the red checkmark)
- [ ] Confirm the failing run's trigger: push, PR, Dependabot, schedule, manual (`workflow_dispatch`)
- [ ] Note the commit/ref that ran — is it the latest, or a stale commit?
- [ ] Check whether the failure is deterministic (re-run and see if it fails again)

Commands:
```bash
gh run list --workflow=<name>          # recent runs
gh run view <run-id> --log-failed      # failed step logs only
gh run rerun <run-id>                  # re-run to test flakiness
gh workflow run <name>                 # manual trigger
```

## Step 2 — Classify the failure

| Class | Symptoms | Typical fix |
|---|---|---|
| Flaky test | fails intermittently, passes on re-run | fix the test (determinism), not the pipeline |
| Missing secret | "secret not found", empty env | move secret to the correct scope (Actions vs Dependabot secrets) |
| Permission denied | 403 / `insufficient permission` / push rejected | set `permissions:` or use a token with the right scope |
| Dependency drift | lock file mismatch, `npm ci`/`pip install` failure | commit the lock file; install from lock file, never fresh-resolve |
| Environment drift | works locally, fails in CI | align runner (OS/versions), cache bust, reproduce with `act` |
| Race/ordering | depends on another job or service that isn't ready | add `needs:`, wait steps, or service containers |
| External service down | network/API timeouts in CI | mock/fake external calls in CI, or mark the step as non-blocking |
| Script error | a `run:` step returns non-zero | read the exit code and stderr; add `set -euo pipefail` to catch silent failures |

## Step 3 — Fix the root cause

- [ ] Reproduce locally or with `act` (`act -j <job>` runs a job in a container) before editing blindly
- [ ] Fix the cause, not the symptom (do not just add a retry unless it is a genuine flake)
- [ ] Add `timeout-minutes` to steps that can hang, so failures are fast and visible
- [ ] Pin third-party actions to a full commit SHA for supply-chain safety (see Dependabot for `github-actions` ecosystem)
- [ ] Use `permissions:` at the top of the workflow to grant least privilege (`contents: read` default)
- [ ] Prefer `pull_request` over `pull_request_target`; never checkout and run untrusted PR code with a write-capable token

## Step 4 — Confirm and prevent recurrence

- [ ] Re-run and confirm green
- [ ] Record the root cause in the PR/commit message
- [ ] If a secret was missing, document it (name + where, never the value) in the deployment/README docs
- [ ] If it was flaky, file a tracking issue — a flaky test is a bug, not noise

---

# Part 2 — Dependabot

## The Three Pillars (understand which one you are dealing with)

| Pillar | What it does | Trigger | Notes |
|---|---|---|---|
| **Alerts** | Flags vulnerable dependencies | On CVE disclosure | Requires dependency graph enabled |
| **Security updates** | Opens a PR to fix a vulnerable dep | On a fix being available | Independent of your `schedule` |
| **Version updates** | Opens PRs to bump stale deps | Your `dependabot.yml` schedule | The main source of PR noise |

Do **not** slow security updates by slowing version-update cadence — security PRs are triggered by disclosures, not by `schedule`.

## Configuring `dependabot.yml` (noise reduction, done right)

```yaml
version: 2
updates:
  - package-ecosystem: "github-actions"
    directory: "/"
    schedule: { interval: "weekly" }
    groups:
      all-actions:
        patterns: ["*"]

  - package-ecosystem: "npm"
    directory: "/"
    schedule: { interval: "weekly" }
    cooldown: { default-days: 7 }      # let fresh releases age before bumping
    open-pull-requests-limit: 10
    groups:
      minor-and-patch:
        update-types: ["minor", "patch"]   # majors stay separate for human review
      types:
        patterns: ["@types/*"]
```

- [ ] Set `interval` to `weekly` or `monthly` (never `daily`) for version updates
- [ ] Group updates (`groups` + `patterns`) to collapse N PRs into one
- [ ] Use `cooldown` so brand-new releases (higher regression risk) have a few days to prove themselves
- [ ] Cap the queue with `open-pull-requests-limit`
- [ ] Cover every ecosystem you ship (`github-actions`, `npm`, `pip`, `maven`, `docker`, `gomod`, …)
- [ ] For monorepos, use `directories:` + `group-by: dependency-name` to collapse one bump across many dirs

## Token and permission model (the #1 cause of "works for me, fails for Dependabot")

- Dependabot-triggered workflows get a **read-only `GITHUB_TOKEN`** and **cannot read normal Actions secrets** (by design, to stop a compromised dependency stealing secrets).
- Fixes:
  - `if: github.actor != 'dependabot[bot]'` to skip workflows that need write access.
  - Grant only the scopes you need via `permissions: { contents: write, pull-requests: write }`.
  - Store secrets Dependabot needs as **Dependabot secrets** (same `secrets.NAME` syntax, separate store).

## Auto-merge (patch/minor only — the iron rule)

```yaml
name: Dependabot auto-merge
on: pull_request

permissions:
  contents: write
  pull-requests: write

jobs:
  auto-merge:
    runs-on: ubuntu-latest
    if: github.actor == 'dependabot[bot]'
    steps:
      - id: meta
        uses: dependabot/fetch-metadata@v3
        with:
          github-token: "${{ secrets.GITHUB_TOKEN }}"
      - name: Enable auto-merge for patch & minor
        if: |
          steps.meta.outputs.update-type == 'version-update:semver-patch' ||
          steps.meta.outputs.update-type == 'version-update:semver-minor'
        run: gh pr merge --auto --merge "$PR_URL"
        env:
          PR_URL: ${{ github.event.pull_request.html_url }}
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

- [ ] Auto-merge **patch/minor only**; `semver-major` always goes to a human
- [ ] Always keep the `if: github.actor == 'dependabot[bot]'` guard (otherwise it reacts to third-party PRs)
- [ ] Pair auto-merge with **required status checks** (lint/typecheck/test/build) so CI is the safety valve — `gh pr merge --auto` only merges when checks pass
- [ ] Use `fetch-metadata` outputs (`update-type`, `dependency-type`, `compatibility-score`, `alert-state`, `cvss`) for finer policy (e.g. route `direct:production` majors and critical `cvss` alerts to humans)

## Resolving a failing/conflicting Dependabot PR

- [ ] **Conflicts:** `gh pr checkout <pr>` then `git merge main` (or the PR's rebase command) and push — the next scheduled run will try again
- [ ] **CI failure:** treat it as a real CI failure (Part 1) — the new version broke a test; investigate whether it is a real regression or a test that assumed the old version
- [ ] **Secrets unavailable:** move the secret to Dependabot secrets (see above)
- [ ] **Stale PR:** close it and let the next schedule open a fresh one against current `main`

## Triaging a Dependabot alert

- [ ] Confirm the vulnerable package is actually in the **dependency graph** and reachable from your code
- [ ] Check `cvss` / severity and whether the vulnerable code path is exercised (transitive dev-only deps are lower priority)
- [ ] Apply the fix if available (security update PR); if no fix, mitigate (pin, remove, or document the accepted risk with a reason)
- [ ] Define an SLA: critical within N business days, high within M — enforce it, do not let alerts rot

---

## Common Mistakes

- Re-running a red pipeline repeatedly instead of reading the log.
- `permissions: write-all` or `pull_request_target` + checkout of untrusted code — a token-exfiltration path.
- Auto-merging `semver-major` — unattended breaking changes.
- Auto-merge with no required checks — "safe automation" with no safety valve.
- Slowing Dependabot's schedule thinking it delays security fixes (it does not — they are disclosure-triggered).
- Assuming Dependabot PR failures are "Dependabot's fault" — usually a real regression or a missing secret.

---

## Related Skills

- `dependency-stability` — choosing stable, recent versions in the first place.
- `dependency-management` — selection criteria, pinning, and scanning policies.
- `git-conventions` — branching/merge practices these PRs must follow.
- `deployment` — CI/CD gates that must pass before this is mergeable.
