# Two week plan for two junior engineers

This plan covers two junior engineers for two weeks on the Retail Support Agent after the core release. The goal is to harden the delivered product without weakening the money, isolation and evaluation guarantees.

## Week 1: split and foundations

Engineer A owns worker and money path hardening. They add focused unit tests for the refund executor branches that remain below the coverage target, including timeout reconciliation, permanent provider rejection, ledger mismatch, retry exhaustion and prune behaviour. They also run the chaos drill against the local compose stack, record the result and fix any test gaps it exposes.

Engineer B owns the customer and staff surfaces. They add page route tests for the demo chat, approval queue and analytics views, check that every rendered value is escaped and every action card shows the language, status and policy version, and verify the login, approve and reject flow through the browser form. They also update the README and RUNBOOK commands against a fresh clone.

Both engineers share one rule: one ticket per change, tests in the same commit, and a short note in `CHANGELOG.md` under the unreleased section.

## Week 2: integration and review

Engineer A works on the analytics and observability follow ups: add missing assertions for the per customer drilldown, verify the ingestion report matches the cleaning report after re-ingestion, and confirm the outbox and WAL health query output is documented in the RUNBOOK.

Engineer B works on documentation and quality gates: confirm the MkDocs strict build includes every page, run the secret scan and dependency audit, and add accessibility checks to the demo page forms and error messages. They also prepare the short demo script for the product owner.

## What we will not build

The team will not add real WhatsApp, Messenger or Instagram connectors, customer accounts, partial refunds, push notifications, Grafana, a real MCP server, Terraform, Kubernetes, a Node toolchain, or any new provider SDK. Those items are out of scope for v1 in the PRD, and adding them in a two week hardening window would dilute the review and test effort. Bonus items such as vision, voice and alerts stay behind the core gates and need their own tickets before work starts.

## How their work is checked

Every pull request goes through a peer review and a senior review before merge into `dev`, and every push to `dev` or `main` needs the product owner's approval. Local gates before review are ruff lint and format, mypy and pyright, bandit, pip-audit, vulture, pytest with the coverage thresholds, the MkDocs strict build, the secret baseline hook and the customized end to end verification script. Money and identity changes also need a unit or integration test that would fail if the guard were removed. At the end of each week the engineers demonstrate the working feature against the compose stack and record the evidence in the ticket.
