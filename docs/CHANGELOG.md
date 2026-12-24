# Changelog

All notable changes to this project are documented here. The format follows Keep a Changelog, and versioning follows SemVer via commitizen.

## [Unreleased]

### Changed

- Quickstart runs the stack through the compose app service (migrations, ingestion and server in one step), with host-side alternatives documented for the remapped ports.

### Added

- Product documentation set: PRD (approved baseline), SPEC, ARCHITECTURE, SYSTEM_DESIGN with Mermaid diagrams, PLANNING, ENGINEERING_DECISIONS (ED-01 to ED-36), MUST_DO_CHECKS, TASKS, the v1 ticket tree, TRACEABILITY_MATRIX, RUNBOOK, and the docs index.
- AI tooling disclosure (docs/AI_TOOLING.md) per U-20.
- Repository tooling: pyproject with lean runtime and dev dependency groups, generated requirement locks, pre-commit configuration, MkDocs configuration, secrets baseline, and the customized e2e verification gate.
- Infrastructure as code: Dockerfile, docker-compose.dev.yml, docker-compose.prod.yml, .dockerignore, nginx site with rate limit snippet, deploy and rollback scripts, and the CI v1 workflow (lint, types, security, tests, docs, image publish).
