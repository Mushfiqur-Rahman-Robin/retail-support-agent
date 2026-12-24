
> **Project note (2026-12-24).** This skill library is bundled reference material shared across projects. Skills targeting stacks this project does not use (Next.js, Lighthouse, Cloudflare) are reference only and are not loaded here (see the repository AGENTS.md for the loaded set and ED-04, ED-13 for the stack decisions). The library itself carries its own MIT license as stated below. The product in this repository is proprietary.

# Coding Rules for LLM Agents

A collection of **universal, reusable coding rules** packaged as `SKILL.md` files for LLM coding agents. Each skill encodes a non-negotiable standard for one area of software development — from API design and database queries to LLM app architecture and release gates — so agents produce consistent, secure, and production-ready code on every project.

All skills are language-agnostic where possible and licensed under **MIT**.

## How It Works

Each skill is a single `SKILL.md` file with:

- **Frontmatter** (`name`, `description`, `license`) — lets agents discover and load the skill automatically.
- **Purpose** — why the rule exists.
- **When to Use** — the situations that trigger the skill.
- **Rules / Checklist** — the concrete, verifiable standards to follow.
- **Review Checklist** — a go/no-go gate for merging or releasing.

Skills reference each other when their rules overlap (e.g. `llm-development` depends on `llm-performance-kpis`, `logging-and-tracing`, and `error-handling`), forming a coherent rule graph rather than isolated documents.

## Installation & Usage

Point your agent at the skills directory. For example, in opencode agents, reference the rule files from your agent definitions:

```
.agents/skills/coding-rules/<skill-name>/SKILL.md
```

To load a skill, give the agent its path (or configure it as an agent skill). The agent reads the `description` and `name` from the frontmatter to decide when to apply it.

There is no code to install — the skills are plain Markdown consumed directly by the agent's context.

## Skill Catalog

### Process & Quality Gates
| Skill | Purpose |
|---|---|
| [execution-principles](execution-principles/SKILL.md) | The universal ground rules for every task in every repo — read everything first, re-verify claims, nothing hallucinated, no fake green, never break anything, frozen means frozen, main is sacred, secrets never exposed |
| [task-decomposition](task-decomposition/SKILL.md) | Turns `TASKS.md` tasks into detailed tickets with checkboxed subtickets in `docs/tickets/*.md`, 100% aligned to SPEC + PRD |
| [best-practice-advocate](best-practice-advocate/SKILL.md) | Strict modular-monolith + implementation advocate that grills/regrills after every iteration |
| [quality-gates](quality-gates/SKILL.md) | Multi-role review (PM, Solution Architect, QA, DevOps, CTO) synthesized into a go/no-go decision |
| [e2e-verification](e2e-verification/SKILL.md) | The `e2e_implementation_verification.sh` gate that enforces all rules in one deterministic pass |
| [lighthouse-gates](lighthouse-gates/SKILL.md) | Lighthouse 95+ in every category on mobile *and* desktop — the score is a hard gate, regressions are blocking |
| [retrospective](retrospective/SKILL.md) | Maintains `RETRO.md` — captures learnings after each iteration, bug fix, and release, turning recurring mistakes into action items and rules |
| [code-reviewer](code-reviewer/SKILL.md) | Correctness, safety, maintainability, and auditability review for backend and AI-integrated projects |
| [alignment-checker](alignment-checker/SKILL.md) | Verifies implementations match agreed specs, design decisions, and requirements |
| [verify-alignment](verify-alignment/SKILL.md) | Release gate that synthesizes review, alignment, security audit, and tests into a go/no-go decision |
| [test-runner](test-runner/SKILL.md) | Test organization, unit/integration principles, mocking rules, and coverage standards |
| [security-auditer](security-auditer/SKILL.md) | Input validation, auth, data isolation, secrets management, and safe error handling |
| [framework-best-practices](framework-best-practices/SKILL.md) | Current, idiomatic, and safe FastAPI, Django, React, and Next.js patterns |

### Architecture & Design
| Skill | Purpose |
|---|---|
| [architecture](architecture/SKILL.md) | Reads and maintains `ARCHITECTURE.md` so every change respects the agreed design |
| [design-patterns](design-patterns/SKILL.md) | Choosing and applying design patterns without over-engineering |
| [refactoring](refactoring/SKILL.md) | Safe refactoring that improves design without changing external behavior |
| [complexity-optimization](complexity-optimization/SKILL.md) | Time/space complexity analysis and a measurement-first optimization approach |
| [dead-code-removal](dead-code-removal/SKILL.md) | Safe removal of unused imports, dead branches, stale flags, and orphaned helpers |
| [type-safety](type-safety/SKILL.md) | Strict runtime type safety via boundary enforcement and validation (Pydantic/Zod) |
| [naming-conventions](naming-conventions/SKILL.md) | Consistent naming for modules, classes, functions, DB fields, and tests |
| [api-design](api-design/SKILL.md) | Clean HTTP API design: REST conventions, versioning, and error formats |
| [error-handling](error-handling/SKILL.md) | Exception design, error propagation, structured logging, and graceful degradation |

### Data, Config & Dependencies
| Skill | Purpose |
|---|---|
| [database-management](database-management/SKILL.md) | Schema evolution, backward-compatible migrations, ORM pitfalls, connections |
| [database-query-optimization](database-query-optimization/SKILL.md) | Index strategy, query plans, N+1, batching, pagination, and ORM best practices |
| [config-management](config-management/SKILL.md) | Centralized config, `.env`/`config.yml` boundaries, no hardcoded magic numbers |
| [dependency-management](dependency-management/SKILL.md) | Selection criteria, version pinning, security scanning, and update practices |
| [dependency-stability](dependency-stability/SKILL.md) | Picking dependency versions that are recent but proven — no bleeding-edge, no abandoned packages |

### Delivery & Operations
| Skill | Purpose |
|---|---|
| [deployment](deployment/SKILL.md) | Pre-deploy checks, deployment steps, validation, and rollback |
| [dockerfile-optimization](dockerfile-optimization/SKILL.md) | Lean, secure, reproducible Dockerfiles (multi-stage, non-root, health checks) |
| [observability](observability/SKILL.md) | Distinguishing logs/metrics/traces and monitoring/alerting standards |
| [logging-and-tracing](logging-and-tracing/SKILL.md) | Structured logging and distributed tracing for Python services |
| [performance-and-scaling](performance-and-scaling/SKILL.md) | Background jobs, caching, rate limiting, and resource management |
| [changelog-maintainer](changelog-maintainer/SKILL.md) | `CHANGELOG.md` upkeep (Keep a Changelog, versioning, update triggers) |
| [documentation-writer](documentation-writer/SKILL.md) | Docstrings, README, CHANGELOG, ARCHITECTURE, and API docs |
| [git-conventions](git-conventions/SKILL.md) | Commit messages, branching, PR standards, and merge practices |
| [ci-remediation](ci-remediation/SKILL.md) | Diagnosing/fixing GitHub Actions failures and resolving Dependabot alerts & PRs |
| [cloudflare-configuration](cloudflare-configuration/SKILL.md) | Hardening a Cloudflare zone: SSL/TLS, WAF, headers, DNSSEC, Zero Trust, API tokens |

### LLM & AI Systems
| Skill | Purpose |
|---|---|
| [llm-development](llm-development/SKILL.md) | Model-agnostic LLM architecture: provider abstraction, reasoning levels, guardrails, caching, prompt versioning, observability |
| [llm-performance-kpis](llm-performance-kpis/SKILL.md) | Mandatory per-request LLM KPIs: TTFT, tokens/sec, latency, throughput, retrieval quality |
| [rag-systems](rag-systems/SKILL.md) | Chunking, embeddings, hybrid retrieval, reranking, indexing, caching, and RAG evaluation |
| [prompt-writer](prompt-writer/SKILL.md) | Authoring safe, grounded, versioned LLM prompt templates |

## Project Structure

```
coding-rules/
├── README.md
├── e2e_implementation_verification.sh   # the mandatory gate script (copy into each project)
└── <skill-name>/
    └── SKILL.md        # the rule itself (frontmatter + purpose + rules + checklist)
```

The `e2e-verification` skill is backed by the runnable
`e2e_implementation_verification.sh` gate at the repo root. It enforces the
whole workflow in one deterministic pass, with every check mapped to the skill
that governs it. Copy it into each project and wire it into that project's
`AGENTS.md` and CI (see the `e2e-verification` skill for the wiring guidance).

## Related Skills

Some skills are designed to be used together:

- **Release pipeline**: `test-runner` → `code-reviewer` → `security-auditer` → `alignment-checker` → `lighthouse-gates` → `quality-gates` → `verify-alignment`
- **Workflow pipeline**: `execution-principles` (always) → `task-decomposition` → `best-practice-advocate` (every iteration) → `quality-gates` → `e2e-verification` → `retrospective` (after each iteration)
- **LLM stack**: `llm-performance-kpis` → `llm-development` → `rag-systems` → `prompt-writer`
- **Data layer**: `database-management` → `database-query-optimization` → `config-management`
- **Delivery & infra**: `ci-remediation` + `dependency-stability` + `cloudflare-configuration`

## License

[MIT](LICENSE)
