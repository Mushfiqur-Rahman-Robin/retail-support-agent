# AGENTS.md - Retail Support Agent

An AI support agent for a retail group with three brands: Aurora (fashion), ByteKart (electronics), GreenLeaf (grocery). Customers write in Bangla, English and Banglish. The agent answers from that brand's policy and that customer's orders only, supports lookup, cancel, address change, refund request and handover, and moves money only through the bundled payment provider mock with human gates where the rules demand them.

**Current status: implementation, Day 3 and all four gated bonus items complete up to product owner gates.** The PRD (v1.0, approved 2026-12-24, with owner-authorized 2026-12-26 notes) and the approved doc set are the locked baseline. Day 2 and Day 3 code, reports, tests, workflows and companion documents are on dev, together with the 2026-12-26 UI v2, provenance page, OpenRouter fallback credential rotation, single production `.env` convention, analytics error semantics, multimodal inputs and Bangladeshi tone (ED-55 to ED-62), OpenRouter and Gemini media chain with Gemini Transcribe 1 voice fallback and media cost accounting (ED-63, ED-64), persisted event message types with earlier photo wording later superseded by the hard gate (ED-65), earlier advisory photo reply wording alignment with the U-19 history owner decision to keep existing history as is without a rewrite (ED-66), and the hard damage photo gate required by the client data pack with migration 0006 and staff approval blocking (ED-67). The four bonus items (analytics alerts, damage photo vision check, Bangla voice message intake and generated red team suite) are implemented and tested. The ED-64, ED-65 and ED-66 work is pushed to `origin/dev` after owner approval on 2026-12-26. The ED-67 changes are pushed to `origin/dev` on 2026-12-26 with CI run 51969906011 green on 406a7bf, including the live 39 case evaluation gate. Deployment started on 2026-12-27: DNS A record for `assignment.mushfiqurrahmanrobin.com`, VPS SSH deploy key and GitHub secrets and variables are configured. The ED-68 strict browser CORS allowlist, production host port move from 18000 to 18010 and nginx 1.18 compatibility with ACME webroot readiness were pushed to `origin/dev` on 2026-12-27 with CI run 52075032191 green on d97c4b2, including the live 39 case evaluation gate. Live production is deployed at https://assignment.mushfiqurrahmanrobin.com from main bf53e41 (release e1c2cbb plus guarded cleanup, telemetry masking fix and six character UI revision display) after a rollback drill and restore, and the live `/health` reports revision bf53e41 with database and redis ok. Remaining owner actions are recorded in docs/TRACEABILITY_MATRIX.md and the local gitignored `.owner-actions.local.md`: record the walkthrough video, complete the final manual visual walkthrough, keep the live URL up for 7 days after delivery and adjust the cleanup timer if the delivery date moves. AI tooling disclosure final review, RET-1 retrospective, Logfire attach, live evaluation, red team and load runs and cleanup timer installation are complete, while tag protection, branch protection and backup schedule were explicitly skipped by the owner. Do not invent implementation details that contradict docs/SPEC.md or docs/ARCHITECTURE.md.

---

## Read these first (in order)

| Doc | Role |
|---|---|
| docs/PRD.md | Product source of truth, approved and locked. Where PRD and SPEC differ, the PRD wins unless SPEC records an approved ED. |
| docs/SPEC.md | What we build: behavioral contracts, data model, APIs, LLM layer, guardrails, money, evaluation, configuration, coding standards. |
| docs/ARCHITECTURE.md | How it fits together: component map, module boundaries, data flow, deployment view, review checklist (Section 9). |
| docs/SYSTEM_DESIGN.md | ER and sequence diagrams (Mermaid, ED-35). |
| docs/PLANNING.md | Phase gates, task breakdown, DoD, risks. |
| docs/ENGINEERING_DECISIONS.md | ED-01 to ED-50 with rationale. New decisions take the next number. |
| docs/MUST_DO_CHECKS.md | Session checklist: standing instructions, verification gates, self-maintaining. |
| docs/AI_TOOLING.md | AI tooling disclosure (U-20), updated as the build proceeds. |
| .agents/personal-workflow/ | The product owner's standing behavioral demands, binding in every session. |
| .agents/skills/ | Coding rule skills, loadable by name (see catalog below). |

Any change touching a module boundary, data flow, external dependency, API contract, or the money path must first pass the ARCHITECTURE review checklist (Section 9).

## Repository layout

```
docs/                     PRD + full engineering doc set + tickets/v1/
  reports/                generated reports (eval, load, data cleaning), committed
  assets/                 Mermaid diagram sources
.agents/                  personal-workflow + skills (coding rules)
src/                      application packages (Day 1 onward):
                          api, agents, domain, llm, guardrails, cache,
                          infrastructure, workers, policies, staff,
                          observability, config, eval, cli
frontend/                 Jinja2 templates + static assets (no Node toolchain, ED-04)
tests/                    unit and integration tests
data/seed/                byte identical invented sample data (ED-06)
deploy/                   nginx site, deploy.sh, rollback.sh, check-env.sh (ED-05)
load/                     Locust scenarios (Day 3)
docs/reports/             generated, committed reports
e2e_implementation_verification.sh   mandatory local gate (ED-30)
pyproject.toml            root Python project (ED-17), hatchling, Python 3.13
requirements.txt          runtime lock (uv pip compile)
requirements.dev.txt      dev lock (uv pip compile --extra dev)
```

## Personal workflow: standing instructions (binding, no exceptions)

1. Documents first, code second. The approved doc set is the source of truth before any code.
2. Never break working code, the server, or the agreed design. Destructive actions get asked first.
3. Stay in scope: current ticket, current phase. No build ahead, no over engineering.
4. Verification over assumption. Nothing hallucinated. Claims re-verified against files, scripts, and terminal output.
5. Real improvements only. No hacks, no fake green, no weakened gates.
6. Test driven. Tests, docs and tickets are part of done.
7. Grill and regrill with fresh independent passes, and report honest gaps straight.
8. Branch and push discipline: feature branch into dev, explicit merges to main, main is sacred. **Ask before every push. Never push unprompted** (U-14).
9. No secret leakage, ever. Read key names, never key values. `.env` untracked, placeholders inert, scans green.
10. The repository stays publishable: no engagement origin anywhere in files or new history (U-19). Existing ancestral history is kept as is by owner decision (ED-66).
11. If a decision needs the product owner's output, ask. Common ground trade-offs are decided by engineering and recorded as EDs.

## Coding rules are loadable skills

Load the governing skill before writing code in its area. Catalog: `.agents/skills/README.md`.

- Process and quality: task-decomposition, best-practice-advocate, quality-gates, e2e-verification, retrospective, alignment-checker, verify-alignment, code-reviewer, test-runner, security-auditer, framework-best-practices, execution-principles.
- Architecture and design: architecture, design-patterns, refactoring, complexity-optimization, dead-code-removal, type-safety, naming-conventions, api-design, error-handling.
- Data, config, dependencies: database-management, database-query-optimization, config-management, dependency-management, dependency-stability.
- Delivery and operations: deployment, dockerfile-optimization, observability, logging-and-tracing, performance-and-scaling, changelog-maintainer, documentation-writer, git-conventions, ci-remediation, lighthouse-gates, cloudflare-configuration.
- LLM systems: llm-development, llm-performance-kpis, rag-systems, prompt-writer.

Mandatory gates. alignment-checker and verify-alignment before merge. quality-gates and e2e-verification before any task is called done. best-practice-advocate after every iteration. task-decomposition produces the tickets. retrospective feeds MUST_DO_CHECKS (RETRO.md itself is written after delivery, ED-31).

## Workflow pipeline

1. Plan against the SPEC and the current ticket.
2. Implement test driven, small focused changes, docs and ticket updated in the same change.
3. Grill with best-practice-advocate after every iteration.
4. Gate: quality-gates, verify-alignment, alignment-checker.
5. Verify locally: ./e2e_implementation_verification.sh (mandatory, non-zero exit is blocking).
6. Push only with the product owner's approval for that push. Verify CI green on the pushed SHA.
7. Retrospective lessons land in MUST_DO_CHECKS immediately.

## Product facts that must be honored in code

- Identity is (tenant, phone_e164). Tenant scope lives inside every query (FR-04, FR-17).
- Reply in the customer's language per message: Bangla, Banglish, English, with the conversation fallback chain (ED-08).
- Money: integer BDT, strict threshold above BDT 2,000 needs staff approval, at or below needs the customer's quoted confirmation (ED-11, ED-16). Idempotency keys are created when the request row is created and are immutable.
- Aurora damaged-item refunds require a damage photo and a damaged vision verdict before a refund request is accepted and before staff approval (ED-67). Missing or unconfirmed photos create no refund request.
- Policy silence routes to handover, never invents a rule (ED-09). ByteKart warranty duration is never stated.
- The supervisor never interprets meaning. It validates structure, verifies claims against the database, and routes (PRD Section 12).
- No provider SDKs in feature code, adapters only (ED-21). No agent framework (ED-22).
- Every external call has a timeout, bounded retries (max 2), and a fallback (U-05).
- Every decision, money transition, and staff action is audited, append only (FR-19).

## Conventions that are non-negotiable

- Docstrings on every public module, class, function, method (PEP 257). No commented out code.
- Naming: snake_case modules and functions, PascalCase classes, UPPER_SNAKE_CASE constants, is_/has_/can_/should_ booleans, no abbreviations.
- Pydantic strict schemas at every boundary: parse, do not validate, extra fields forbidden, enums for bounded sets.
- Config only through src/config/settings.py. No env reads in feature code, no magic numbers.
- Errors are typed domain exceptions, never swallowed. Timeouts on every network call.
- Conventional commits, one logical change per commit, subject 72 chars. Update CHANGELOG [Unreleased], the ticket, and any affected doc in the same change.

## Verification gates (run before finishing any task)

| Gate | Command |
|---|---|
| Local end to end gate | ./e2e_implementation_verification.sh |
| Lint and format | ruff check . and ruff format --check . |
| Types | mypy src tests and pyright |
| Security | bandit and pip-audit and vulture |
| Tests and coverage | pytest, >= 80 overall, >= 85 money and identity core |
| Docs | mkdocs build --strict |
| Secrets | detect-secrets scan --baseline .secrets.baseline |
| Stack | docker compose -f docker-compose.dev.yml up -d, alembic upgrade head |

Full details and session-start sync: docs/MUST_DO_CHECKS.md.

## Working agreements

- Locked docs are never edited without the product owner's explicit instruction for that file. TASKS and tickets are tick only, with evidence, in the same change.
- MUST_DO_CHECKS.md is self-maintaining: new standing instructions land there in the same session.
- Session start: fetch all branches, bring up the dev stack, alembic upgrade head (MUST_DO Section 4).
- No task without its ticket. No ticket ticked without evidence. No push without asking.
