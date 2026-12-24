# Retail Support Agent documentation

The AI support agent for a retail group with three brands: Aurora (fashion), ByteKart (electronics), GreenLeaf (grocery). Customers write in Bangla, Banglish or English. The agent answers from that brand's policy and that customer's orders only, takes safe actions, and moves money only through gated paths that can never double refund.

## Documentation map

| Document | What it is |
|---|---|
| [PRD](PRD.md) | Product requirements, approved baseline (v1.0, 2026-12-24) |
| [SPEC](SPEC.md) | Behavioral contracts: every requirement, the data model, APIs, LLM layer, guardrails, money, evaluation, configuration, coding standards |
| [ARCHITECTURE](ARCHITECTURE.md) | Component map, module boundaries, data flow, deployment view |
| [SYSTEM_DESIGN](SYSTEM_DESIGN.md) | Entity relationships and interaction sequences as diagrams |
| [PLANNING](PLANNING.md) | Delivery phases, gates, risks |
| [ENGINEERING_DECISIONS](ENGINEERING_DECISIONS.md) | The decision log (ED-01 to ED-36) with rationale |
| [MUST_DO_CHECKS](MUST_DO_CHECKS.md) | Standing instructions and the verification gates |
| [TASKS](TASKS.md) | The task list (tick only) |
| [tickets/v1](tickets/v1/README.md) | One ticket per task with the coverage map |
| [TRACEABILITY_MATRIX](TRACEABILITY_MATRIX.md) | Requirement to ticket to verification |
| [RUNBOOK](RUNBOOK.md) | Run, deploy, rollback, operate |
| [CHANGELOG](CHANGELOG.md) | Change history |
| [AI_TOOLING](AI_TOOLING.md) | Which AI coding tools were used and where they were wrong |

## The one paragraph version

A deterministic supervisor runs every incoming message through the same stations: validate, dedup, order, guardrail, identity, intent, handler, output guardrail, composition, audit. Small specialized LLM agents handle language detection, intent extraction, reply composition, and classification. Money moves only through a Postgres outbox with immutable idempotency keys, human approval above BDT 2,000, and a quoted confirmation for the paths without another human gate. Tenant isolation is enforced inside every query. Every reply and refund can be explained from its audit chain.
