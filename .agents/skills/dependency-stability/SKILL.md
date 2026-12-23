---
name: dependency-stability
description: Choose stable, recent, low-risk dependency versions. Use before adding or upgrading a dependency to pick versions that are current but proven (no brand-new releases, no abandoned packages, no known issues).
license: MIT
---

# Skill: Dependency Stability

## Purpose
"Recent" and "stable" are in tension: the newest release has the newest fixes but also the newest bugs; an old release is proven but may be unmaintained or vulnerable. This skill gives concrete, verifiable heuristics to pick a version that is **as recent as is safe** and has **no known issues**, and to avoid the two failure modes at either end — bleeding-edge regressions and abandoned-package risk.

It complements `dependency-management` (selection criteria, pinning, scanning policy) with the *version-choice* decision itself.

---

## When to Use

- Before adding any new dependency or plugin
- When a dependency is out of date and needs a version bump
- When Dependabot/Renovate opens a version-update PR (decide merge vs. wait)
- When choosing between two competing libraries

---

## Selection Heuristics (Run Before Adding)

Ask and verify each of the following against the actual package registry / repository, not memory:

### 1. Is it maintained?
- [ ] Last release within a reasonable window (not "no commit in 2+ years")
- [ ] Active maintainers responding to issues and PRs
- [ ] Issues are triaged; security reports are handled promptly
- [ ] No "unmaintained"/"deprecated" notice on the repo or registry

### 2. Is it adopted?
- [ ] Healthy download/usage count (a well-adopted package gets CVEs found and fixed fast)
- [ ] Recent activity in the ecosystem (examples, releases, community)
- [ ] A single-maintainer project with no other users is a bus factor risk — document it if you accept it

### 3. Is it safe?
- [ ] `npm audit` / `pip-audit` / `trivy` / `osv-scanner` reports **no known vulnerabilities** in the resolved version *and* its transitive deps
- [ ] License is compatible with the project's use
- [ ] The transitive dependency tree is reasonable (not pulling in 200 packages for one utility)

### 4. Is the version "mature enough"?
- [ ] Prefer a version that has been released long enough to shake out early bugs (use a **cooldown**: let a release age ~7 days before adopting it, unless it is a security fix)
- [ ] For a brand-new major version (x.0.0), prefer the latest **patch** of that major that has had real-world adoption, and check its migration/breaking-changes notes
- [ ] Avoid adopting a `.0` release of anything critical on the day it ships; security fixes are the exception

### 5. Can we prove it works?
- [ ] The full test suite passes after the change
- [ ] The lock file is committed and CI installs from the lock file, not fresh resolution
- [ ] Breaking-change/migration notes were read (especially for major bumps)

---

## Version Decision Rules

- **Pin exact versions** in production apps (no floating `>=`, `^latest`, `*`); commit the lock file.
- **Separate direct from transitive** dependencies; know which you explicitly depend on.
- **Standardize**: if two packages do the same thing, pick one and use it project-wide.
- **Prefer fewer, well-scoped dependencies** over many tiny ones; a 10-line first-party utility beats a new dependency.
- **Record the reason** for any non-obvious pin (e.g. "pinned lower because v3 removed X") so future reviewers don't "fix" it.

---

## Upgrade Cadence (the "recent but stable" operating loop)

- Update **regularly and in small batches**, not "all at once" (isolates regressions).
- Update **one dependency per branch/PR**; run the full suite before merging.
- Let **security updates** land immediately (they are disclosure-driven, not schedule-driven).
- Use **grouping + cooldown** (Dependabot `groups`, `cooldown`, `open-pull-requests-limit`) so the routine-bump queue is quiet and reviewable — see `ci-remediation`.
- Treat **major version bumps** as potentially breaking: read the changelog, test thoroughly, update `CHANGELOG.md`.
- If an update regresses, pin the previous working version explicitly and open a tracking issue.

---

## Red Flags (Walk Away or Escalate)

- No commits/releases in over ~2 years, unless you consciously accept the maintenance risk and document it.
- Known unpatched CVE in the current version with no fixed release.
- A major rewrite that removed the feature you depend on, released without a migration guide.
- The package is deprecated/superseded and the maintainer says so.
- The dependency is a fork of a maintained upstream "because it was easier" — prefer the maintained upstream.

---

## Common Mistakes

- Installing the `.0` release of a critical dependency on release day.
- Using floating version ranges and then being surprised by a silent breaking change.
- "It's popular" as the only justification — popularity without maintenance is a risk.
- Updating everything at once — makes a regression impossible to isolate.
- Ignoring `npm audit`/`pip-audit` output until after an incident.
- Accepting a dependency with 200 transitive deps for one small utility function.

---

## Related Skills

- `dependency-management` — the broader selection/pinning/scanning policy this skill feeds.
- `ci-remediation` — how to operate Dependabot/Renovate for the upgrade cadence above.
- `security-auditer` — the security lens on dependencies.
