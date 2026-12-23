---
name: framework-best-practices
description: Language/framework-specific best practices for FastAPI, Django, React, and Next.js. Use when writing or reviewing code in these frameworks to apply the current (2026) idiomatic patterns and avoid deprecated or unsafe ones.
license: MIT
---

# Skill: Framework Best Practices

## Purpose
The generic skills in this collection (`api-design`, `error-handling`, `type-safety`, `security-auditer`, …) are language-agnostic. This skill adds the **framework-specific** rules — the idiomatic, current, and safe way to write FastAPI, Django, React, and Next.js in 2026. Many older tutorials and patterns are now deprecated or actively unsafe; following them introduces bugs that only appear in production.

---

## When to Use

- Writing new code in FastAPI, Django, React, or Next.js
- Reviewing or refactoring code in these frameworks
- Migrating an old codebase to current framework versions
- When a generic rule needs its framework-specific application

---

# FastAPI

### Async: `async def` vs `def` (the #1 pitfall)
- Use `async def` **only** when you genuinely `await` an async library inside.
- Use plain `def` for synchronous work (blocking DB drivers, `requests`, CPU-bound) — FastAPI offloads it to a thread pool.
- **Never** put a blocking call inside `async def` — it freezes the whole event loop.
- When in doubt, use `def`.

### Validation & models (Pydantic v2)
- Validate all external input at the boundary with Pydantic v2; use `Field` constraints (`min_length`, `ge`, `pattern`) and `@field_validator` (not the deprecated `@validator`).
- Split **create / update / response** schemas — a single shared model leaks password hashes and internal columns into responses.
- Use `model_validate` for external JSON, `ConfigDict(from_attributes=True)` for ORM objects, and `EmailStr` (from `pydantic[email]`) over hand-rolled regex.

### Dependency injection
- Inject DB sessions, auth, and config via `Depends` + `Annotated` (recommended since FastAPI 0.95): `DbSession = Annotated[AsyncSession, Depends(get_db)]`.
- Use `yield` dependencies for DB sessions so they close after the response; make auth a dependency (`get_current_user`) so every route reuses it.
- Design dependencies to be swappable with `dependency_overrides` in tests.

### Lifecycle & state
- Use a `lifespan` context manager to acquire DB pools, HTTP clients, and models **once** at startup and dispose them on shutdown; share via `app.state`. `@app.on_event` is deprecated.
- Prefer the application-factory pattern (`create_app()`) for testability.

### Security & JWT
- Load config through `pydantic-settings` so missing env vars fail fast at boot.
- Pass an explicit `algorithms=[...]` list to `jwt.decode` (prevents `alg: none`); keep access tokens short-lived (15–30 min) with a separate refresh token.
- Use `PyJWT` (actively maintained) over `python-jose` (unmaintained, CVEs).
- CORS: never `allow_origins=["*"]` together with `allow_credentials=True`.

### Deployment
- Run multiple workers with `fastapi run --workers N` / `uvicorn --workers N` (Gunicorn is no longer the documented default). Install `uvicorn[standard]`.
- Keep `worker_count × db_pool_size ≤ database max_connections`.
- Offload long/CPU/GPU/retry-required work to a queue (Celery/Cloud Tasks) and return `202 Accepted`; `BackgroundTasks` is only for quick, best-effort work.

---

# Django

### Settings & security (run `check --deploy`)
- Run `python manage.py check --deploy` before **every** production deployment; it must be a CI gate, not a manual step.
- `DEBUG = False` in production; `SECRET_KEY` large, random, in env vars (never committed); `ALLOWED_HOSTS` set to real domains (never `['*']`).
- Enforce HTTPS: `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_HSTS_SECONDS` (ramp up gradually), `SECURE_PROXY_SSL_HEADER` behind a proxy.
- Separate settings per environment (dev/staging/prod) via env vars.

### Defenses you must not undo
- Never `|safe` / `mark_safe()` on user content (Django auto-escapes by default); sanitize rich text with `bleach`.
- Never disable CSRF globally; `@csrf_exempt` only for genuinely stateless webhook receivers with their own auth.
- ORM parameterizes queries automatically — never f-string/format user input into `raw()`, `extra()`, or `cursor.execute()`. Audit every `.raw(` in the codebase.

### Auth & accounts
- Harden with `django-axes` (lockout) and rate limiting (`django-ratelimit`) on login, reset, and registration.
- Set `SESSION_COOKIE_HTTPONLY`, `SESSION_COOKIE_SAMESITE = 'Lax'`, `CSRF_COOKIE_HTTPONLY`.
- Use Argon2/PBKDF2; configure the password validators explicitly.
- **Object-level permission** checks, not just view-level — confirm the object belongs to the user (IDOR defense).

### Performance & operations
- Use a production WSGI/ASGI server (never `runserver`); `collectstatic` to `STATIC_ROOT`; store user uploads (`MEDIA_ROOT`) outside the web root and never serve them through Django.
- Enable `CONN_MAX_AGE` for persistent DB connections; cached template loader is automatic with `DEBUG=False`.
- Configure `LOGGING` and `ADMINS` (or Sentry) for error reporting before traffic arrives.

---

# React (19)

### Server vs client
- **Server Components are the default**; mark a component `'use client'` only when it needs interactivity (state, effects, event handlers, browser APIs).
- Push the `'use client'` boundary **as deep as possible** — a small interactive island, not the whole page.
- Pass only serializable props across the boundary (no functions except Server Actions, no class instances); never pass full DB rows — shape a DTO with only what the client needs.

### Data fetching & state
- Fetch data in Server Components with `async`/`await` + `Suspense`, **not** `useEffect(() => fetch(), [])`.
- `use()` unwraps promises/context (and can be called conditionally); never pass an inline-created promise — use a cached promise from a data layer.
- State: `useState` for local UI, Context/Zustand for shared state, URL (`useSearchParams`) for filters/pagination, `useActionState` for form state. Don't reach for Redux by default.

### Mutations
- Use Server Actions for mutations; validate and re-authorize **inside** the action (it is a public POST endpoint, not a private function).
- Return structured errors from actions (don't throw); pair `useActionState` with `useOptimistic` for pending/optimistic UX.

### Performance
- Let the React Compiler handle memoization; only use `useMemo`/`useCallback` manually if the compiler is not enabled.
- Code-split heavy routes (`lazy` + `Suspense`); keep `useEffect` for genuine side effects (subscriptions, timers) with proper cleanup and dependency arrays.
- Avoid hydration mismatches: no `typeof window` branching in first render; defer browser-only reads to `useEffect`.

---

# Next.js (App Router)

### Authorization (CVE-2025-29927 lesson)
- **Never treat `middleware.ts` as the auth boundary.** It runs on the edge and can be bypassed; authorize as close to the data as possible — in the Server Component, Route Handler, or Server Action that touches the data.
- Use middleware only for coarse routing, redirects, headers, and bot blocking; keep it edge-compatible (no Node APIs, no DB calls).

### Data access & secrets
- Build a **Data Access Layer (DAL)** that only runs on the server, performs authorization, and returns minimal DTOs; only the DAL touches `process.env`.
- Mark server-only modules with the `server-only` package (build-time guard against client import).
- Only `NEXT_PUBLIC_*` vars reach the client — never prefix `DATABASE_URL` or `STRIPE_SECRET_KEY`.

### Server Actions & Route Handlers
- Validate every Server Action / Route Handler input (Zod) and re-verify authorization inside (page-level auth does not extend to the action).
- Set `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY` for persistent encryption across builds; configure `serverActions.allowedOrigins` behind reverse proxies.
- Prefer Server Actions for internal mutations; Route Handlers for webhooks/third-party/API semantics.

### Security headers & CSP
- Set `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` in `next.config.js` with `source: '/(.*)'` (covers API routes too).
- Use a **per-request nonce-based CSP** (middleware) rather than `'unsafe-inline'`; include `frame-ancestors 'none'` and `object-src 'none'`. Start with `Content-Security-Policy-Report-Only` before enforcing.
- Pin `next/image` `remotePatterns` to your real hosts (prevents SSRF via the optimizer).

### Caching & rendering
- Next.js 15+ no longer caches `fetch` by default — be explicit (`cache: 'force-cache'`, `revalidate`, `unstable_cache`, `revalidateTag`); never cache personalized/auth-gated data with long revalidate.
- Isolate `cookies()`/`headers()` calls to nested layouts (e.g. `(dashboard)`) so the whole app isn't forced dynamic; add `loading.tsx`/`Suspense` boundaries.
- Verify webhook signatures before processing; sanitize with DOMPurify if rendering rich text.

---

## Cross-Framework Rules (always apply)

- [ ] Follow `type-safety` (Pydantic/Zod at every boundary) and `error-handling` skills.
- [ ] Follow `api-design` for any HTTP surface.
- [ ] Follow `dependency-stability` before adding any framework/plugin/library.
- [ ] Keep framework versions current but not bleeding-edge; migrate deprecated APIs proactively (they emit warnings you are ignoring).

---

## Common Mistakes

- **FastAPI:** blocking calls in `async def`; one shared Pydantic model for create/update/response; `@app.on_event`; `alg: none` JWT downgrade.
- **Django:** `DEBUG=True` in prod; `|safe`/`mark_safe` on user input; string-formatted raw SQL; object-level authorization forgotten.
- **React:** `useEffect` for data fetching; passing whole DB rows across the boundary; `'use client'` on entire pages.
- **Next.js:** middleware-only auth; `NEXT_PUBLIC_` secrets; nonce-less `'unsafe-inline'` CSP; wildcard `next/image` domains.

---

## Related Skills

- `type-safety`, `error-handling`, `api-design`, `security-auditer`, `performance-and-scaling` — the generic rules this skill concretizes.
- `dependency-stability` — how to pick safe framework versions.
- `best-practice-advocate` — the architectural grill that frames these per-framework choices.
