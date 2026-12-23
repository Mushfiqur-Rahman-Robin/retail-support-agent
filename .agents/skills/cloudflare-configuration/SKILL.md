---
name: cloudflare-configuration
description: Secure Cloudflare zone configuration best practices. Use when setting up or hardening a domain on Cloudflare (SSL/TLS, WAF, rate limiting, security headers, DNS/DNSSEC, CAA, Zero Trust/Tunnel, API tokens).
license: MIT
---

# Skill: Cloudflare Configuration

## Purpose
Cloudflare's defaults are **conservative to avoid breaking sites, not to maximize security** — most sites ship with critical protections disabled or misconfigured (an analysis of 12,400+ sites found 68% failing at least one critical check). This skill is the hardening checklist for a Cloudflare-fronted domain, ordered by impact. It applies the operating principle that **code is the source of truth for security headers; the dashboard is for TLS and traffic rules only** (two sources of truth for the same header is guaranteed drift).

---

## When to Use

- Onboarding a new domain to Cloudflare
- Hardening an existing zone
- Before exposing a service to the internet through Cloudflare
- When setting up Cloudflare Zero Trust / Tunnel for internal services
- When managing API tokens and access control

---

## 1. SSL/TLS (do this first — highest impact)

- [ ] Set SSL/TLS mode to **Full (Strict)** — the only mode with genuine end-to-end security. `Flexible` is unencrypted to origin; `Full` accepts invalid origin certs.
- [ ] Install a valid origin certificate first (use Cloudflare **Origin CA**, up to 15 years), then switch to Full Strict — switching before the cert is installed returns **526 errors**.
- [ ] Enable **Always Use HTTPS** (edge redirects HTTP→HTTPS before the request reaches your origin).
- [ ] Set **Minimum TLS Version = 1.2**, enable **TLS 1.3**, set **Cipher Suites = Modern**.
- [ ] Do **not** rely on the dashboard HSTS toggle if your app sets HSTS in code — pick one source of truth (prefer code) and disable the other to avoid drift.

## 2. WAF (Web Application Firewall)

- [ ] Enable the **Cloudflare Managed Ruleset** (CVE/attack signatures; Cloudflare updates it weekly + emergency zero-day releases).
- [ ] Enable **WAF Attack Score** (ML layer for SQLi/XSS/RCE and rule bypasses).
- [ ] Optionally enable the **OWASP Core Ruleset** — it overlaps heavily with the managed ruleset and is prone to false positives; if used, start permissive (PL1 / high score threshold) and tune.
- [ ] Enable **leaked credentials detection** to stop credential stuffing.
- [ ] Create **custom WAF rules** for your traffic (e.g. challenge traffic outside your regions, block known-bad ASNs/UA patterns from logs).

## 3. Rate limiting & bots

- [ ] Create **rate limiting rules** on auth and API endpoints (a starting point: 10–20 req/min per IP on `/login`, `/api/*` → Challenge or Block).
- [ ] Enable **Bot Fight Mode** / Bot Management for defense in depth against scraping and automated abuse.
- [ ] Review WAF/bot logs **monthly**; turn repeat offenders into custom rules.

## 4. Security headers (single source of truth)

- [ ] Set security headers in **one place** — your app (e.g. Next.js `next.config.ts`, a Worker middleware, or the origin server) — *not* via Transform Rules.
- [ ] Required headers: `Strict-Transport-Security`, `Content-Security-Policy` (with a rotating `nonce`, no `'unsafe-inline'` in `script-src`), `X-Frame-Options: DENY` (or `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy`.
- [ ] If you use a Cloudflare Worker for headers, verify the CSP nonce **rotates per request**; a static nonce or `unsafe-inline` means the middleware is not actually attaching.
- [ ] Delete any Transform Rule that also sets security headers (it masks a broken middleware with a weaker policy).

## 5. DNS, DNSSEC & CAA

- [ ] Enable **DNSSEC** on the zone.
- [ ] Add **CAA records** locking certificate issuance to your actual CAs (e.g. `letsencrypt.org` and `pki.goog`), with both `issue` and `issuewild` tags.
- [ ] Keep TXT/CAA records **DNS-only** (proxying does not apply to them).
- [ ] Prefer **proxied** (orange-cloud) DNS records for your origins so real origin IPs are hidden.

## 6. Protect the origin

- [ ] Use **Authenticated Origin Pulls** (mTLS) so only Cloudflare can reach your origin.
- [ ] Restrict your origin firewall to **Cloudflare IP ranges**.
- [ ] Hide your origin IP; never expose it via DNS or leaked headers.
- [ ] Prevent direct-to-origin bypass: your origin should reject any request not from Cloudflare.

## 7. Zero Trust, Tunnel & Access (internal/private services)

- [ ] For internal services, use **Cloudflare Tunnel** (outbound-only connection) — do **not** expose public IPs or open inbound firewall ports.
- [ ] Put apps behind **Cloudflare Access** (identity-aware proxy): authenticate and authorize users before they reach the app; log every event/request.
- [ ] Adopt **Zero Trust** ("never trust, always verify"): per-user/per-device policies via WARP + device posture.
- [ ] Start TLS inspection minimally if at all; build **Do Not Inspect** pass-through policies for certificate-pinned apps and devices that cannot carry the inspection cert.

## 8. API tokens & access control (least privilege)

- [ ] Use **scoped API tokens**, not the global API key; grant only the permissions a tool needs.
- [ ] Restrict tokens by **IP allowlist**, TTL, and specific zones.
- [ ] Rotate tokens; never commit them; store in a secrets manager.
- [ ] Enforce **2FA** on all Cloudflare dashboard accounts.

## 9. Verification (never leave a zone unverified)

Run a smoke test after every change, no matter how small:

```bash
# 1. HTTP must 301 to HTTPS with no HSTS/CSP on the plain-HTTP response
curl -sI http://example.com | grep -iE 'location|strict-transport|content-security'

# 2. HTTPS must return the full header set; CSP nonce must change per request
curl -sI https://example.com | grep -iE 'strict-transport|content-security|x-frame|referrer'
curl -sI https://example.com | grep -io 'nonce-[A-Za-z0-9+/=_-]*'   # run twice, compare

# 3. CAA must list only your issuers
dig +short CAA example.com
```

- [ ] Re-run the smoke test after **every** dashboard change.
- [ ] Re-scan with SSL Labs after TLS changes; no cipher flagged `WEAK`.

---

## Common Mistakes

- Leaving SSL/TLS on `Flexible` or `Full` (not `Full (Strict)`).
- Enabling Full Strict before installing an origin cert (526 errors).
- Setting security headers in both code and the dashboard (drift + `unsafe-inline` masking).
- Ignoring CAA records (allows certificate issuance by an attacker-controlled CA).
- Exposing origin IPs (DNS not proxied, leaked headers).
- Using the global API key instead of scoped tokens.
- Not verifying after changes — a misconfigured redirect or missing header goes unnoticed.

---

## Related Skills

- `security-auditer` — the application-level security rules that complement this edge protection.
- `deployment` — pre/post-deploy validation and rollback that pair with zone changes.
- `framework-best-practices` — how the app sets its own security headers (single source of truth).
- `ci-remediation` — the CI gates for deploying behind Cloudflare.
