---
name: lighthouse-gates
description: Enforce Lighthouse scores of 95+ in every category (Performance, Accessibility, Best Practices, SEO) on both mobile and desktop. Use for any web frontend before merge/release and in CI — run the audit, gate on the score, and investigate every regression.
license: MIT
---

# Skill: Lighthouse Gates

## Purpose
A fast, accessible, best-practice, SEO-sound page is part of product quality — not a nice-to-have bolted on before launch. This skill makes the **Lighthouse score a hard gate**: every page must score **95 or above in every category, on both mobile and desktop**. 95 is the floor, not the target — **the higher the better**, and 100 in every category is the goal. Any drop between iterations is a regression and must be investigated, never absorbed.

Lighthouse covers four categories (PWA was removed in v10):

| Category | What it measures |
|---|---|
| **Performance** | Loading speed and interactivity (lab metrics) |
| **Accessibility** | Usability by everyone (contrast, labels, semantics, ARIA) |
| **Best Practices** | Web-dev hygiene (HTTPS, no console errors, no deprecated APIs) |
| **SEO** | Crawlability and search basics (meta, links, legibility) |

---

## When to Use

- Before merging any frontend change (required for UI work)
- In CI, as a required status check on pull requests
- After any change that can affect rendering, scripts, images, fonts, or layout
- When a score drops between iterations (investigate the cause, do not re-run until it passes by luck)

---

## The Gate (Non-Negotiable)

- [ ] **Performance ≥ 95** — mobile *and* desktop
- [ ] **Accessibility ≥ 95** — mobile *and* desktop
- [ ] **Best Practices ≥ 95** — mobile *and* desktop
- [ ] **SEO ≥ 95** — mobile *and* desktop
- [ ] No category regressed vs. the previous iteration (the higher the better)
- [ ] Audits were **not** disabled to make the gate pass

A score below 95 in any category, on either form factor, is a **blocking** finding.

---

## How the Score Works (facts that shape decisions)

- The Performance score is a weighted average of five lab metrics: **TBT 30%, LCP 25%, CLS 25%, FCP 10%, Speed Index 10%** (Lighthouse 10+, unchanged through v13).
- **TTI is no longer scored or displayed** (removed in Lighthouse 10). **INP is field-only** — it never appears in a lab run; **TBT is its lab proxy**. Optimizing TBT is how you protect real-world interactivity.
- Score bands: 0–49 red, 50–89 orange, 90–100 green. The 95 gate sits deliberately *above* the "green" band — green is not good enough here.
- **Desktop thresholds are stricter than mobile** (Lighthouse uses different scoring curves per form factor). Passing mobile does not imply passing desktop.
- **Budgets were removed from Lighthouse core in v12** — use Lighthouse CI assertions for thresholds.

### Metric targets behind a 95 score

| Metric | Mobile (good ≈ 90) | Desktop (good ≈ 90) | Core Web Vitals (field) |
|---|---|---|---|
| LCP | ≤ 2.5 s | ≤ 1.2 s | ≤ 2.5 s (p75) |
| TBT | ≤ 200 ms | ≤ 150 ms | — (lab proxy for INP) |
| CLS | ≤ 0.1 | ≤ 0.1 | ≤ 0.1 (p75) |
| FCP | ≤ 1.8 s | ≤ 0.93 s | — |
| Speed Index | ≤ 3.4 s | ≤ 1.3 s | — |
| INP | — | — | ≤ 200 ms (p75) |

To clear 95 comfortably, aim well inside these numbers — a metric at the 90 boundary drags the weighted average below 95.

---

## How to Run

### One-off (both form factors)

```bash
# Mobile (default form factor)
npx lighthouse https://staging.example.com/ \
  --output=json --output-path=./lh-mobile.json --quiet \
  --chrome-flags="--headless"

# Desktop (stricter thresholds)
npx lighthouse https://staging.example.com/ \
  --preset=desktop \
  --output=json --output-path=./lh-desktop.json --quiet \
  --chrome-flags="--headless"
```

Read the four category `score` values (0–1) from the JSON and multiply by 100. The e2e gate does this automatically when `LIGHTHOUSE_URL` is set (see `e2e_implementation_verification.sh`, section N).

### CI (Lighthouse CI)

```json
{
  "ci": {
    "collect": {
      "startServerCommand": "npm run start",
      "url": ["http://localhost:3000/", "http://localhost:3000/pricing"],
      "numberOfRuns": 3,
      "settings": { "preset": "desktop" }
    },
    "assert": {
      "assertions": {
        "categories:performance":    ["error", { "minScore": 0.95 }],
        "categories:accessibility":  ["error", { "minScore": 0.95 }],
        "categories:best-practices": ["error", { "minScore": 0.95 }],
        "categories:seo":            ["error", { "minScore": 0.95 }],
        "largest-contentful-paint":  ["error", { "maxNumericValue": 2500 }],
        "cumulative-layout-shift":   ["error", { "maxNumericValue": 0.1 }],
        "total-blocking-time":       ["error", { "maxNumericValue": 200 }]
      }
    }
  }
}
```

Run mobile and desktop as **two separate `lhci autorun` invocations** (one default, one with `--collect.settings.preset=desktop` and a distinct `--upload.githubStatusContextSuffix="/desktop"`), so both gates show up as separate status checks.

**Gotchas:**
- LHCI's documented default `minScore: 1` is not what the implementation does — unset score assertions fall back to **0.9**. Always set `minScore: 0.95` explicitly.
- Use `numberOfRuns: 3` (or more) and prefer `median`/`median-run` aggregation; LHCI's default `optimistic` aggregates the *best* run and hides regressions.
- Lighthouse budgets (`budget.json`) no longer work since v12 — use the assertions above.

---

## Improving the Score (levers by category)

### Performance
- Ship less JavaScript: code-split, tree-shake, lazy-load below-the-fold work (see `framework-best-practices`: Server Components, pushing `'use client'` to leaves).
- Optimize images: modern formats, correct intrinsic size, `next/image`, explicit `width`/`height`, priority/preload only for the LCP element.
- Fonts: `font-display: swap`/`optional`, preload the primary font, subset.
- Avoid long main-thread tasks (>50 ms) — they are what TBT (30% of the score) counts.
- Serve static assets from a CDN/edge with correct caching (see `cloudflare-configuration`, `performance-and-scaling`).
- Reserve space for dynamic content (ads, embeds) — layout shift is 25% of the score.

### Accessibility
- Semantic HTML first (`button` not `div[onclick]`, landmarks, headings in order).
- Visible focus states; full keyboard operability; skip links.
- Contrast ≥ 4.5:1 for text; do not rely on color alone; labeled form controls; `alt` text.
- Test with a screen reader and keyboard only — the score is a floor, not proof of usability.

### Best Practices
- HTTPS everywhere; no mixed content; no console errors; valid `robots.txt`.
- No deprecated APIs; correct image aspect ratios; geolocation/permissions requested only with user consent and a reason.

### SEO
- Unique `title` and `meta description` per page; descriptive link text; crawlable internal links; `hreflang` where relevant; legible font sizes; sized tap targets.

---

## Regression Rule (the higher the better)

- Record the last passing scores (CI artifact or `RETRO.md` note).
- Any drop ≥ 1 point in any category, on either form factor, is a regression: find the cause (usually a new script, font, image, or layout change) and fix it before merging.
- Never "re-run until it passes" — variance hides real regressions. Re-run only after a fix, with `numberOfRuns: 3` and median aggregation.
- Chasing 100: the scoring curve flattens above ~96, so the last points cost real engineering. Spend it where users feel it (LCP, TBT, CLS) first.

---

## Verification Checklist (before declaring a UI task done)

- [ ] Lighthouse run on the staging/production build (not the dev server, which skews scores)
- [ ] Both form factors audited: mobile (default) and desktop (`--preset=desktop`)
- [ ] All four categories ≥ 95 on both
- [ ] Metrics individually inside the target table above
- [ ] No audits disabled to pass; any disabled audit has a documented reason in `RETRO.md`
- [ ] CI gate (`lhci assert`) wired into the PR workflow and green
- [ ] Scores recorded for regression comparison

---

## Common Mistakes

- Auditing the **dev server** — unminified code and HMR make scores meaningless. Audit the built, production-mode output.
- **Testing only mobile** (Lighthouse's default) and assuming desktop passes — desktop thresholds are stricter.
- Asserting the **category score only** — one metric can regress while the weighted average hides it. Assert LCP/CLS/TBT individually as hard gates.
- Leaving LHCI's implicit **0.9 minScore** in place (the documented `1` default is not what the implementation applies).
- Using `optimistic` aggregation and calling variance "luck" — use `numberOfRuns` + median.
- Disabling failing audits to make CI green — that deletes the gate, not the problem.
- Treating the 90-band "green" as passing — the gate here is 95.
- Chasing score points with tricks (preloading everything, lazy-loading above-the-fold images) that hurt real UX.

---

## Related Skills

- `e2e-verification` — the gate script; section N runs this check when `LIGHTHOUSE_URL` is set.
- `framework-best-practices` — Next.js/React patterns that directly move Performance and Accessibility.
- `performance-and-scaling` — caching, CDN, and resource management behind the scores.
- `cloudflare-configuration` — edge caching and asset delivery.
- `quality-gates` — the multi-role release review this feeds.
- `retrospective` — where disabled audits and score regressions must be recorded.
