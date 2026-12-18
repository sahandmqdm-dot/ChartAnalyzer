# Team Workflow

This repository is part of the Atlas quantitative trading ecosystem.

## Repository boundaries

- **AtlasTrading** is the authoritative market-data infrastructure and canonical source of validated market evidence, timestamps, provider capabilities and shared data contracts.
- **APEX-Quant** consumes Atlas contracts for quantitative research, strategy evaluation and decision analysis. It must not create a competing canonical market-data collector.
- **ChartAnalyzer** consumes Atlas contracts for charting, analysis and user-facing workflows. It must not create a competing canonical market-data collector.

Keep each repository independently buildable and testable. Cross-project changes must document the contract/version impact and the required rollout order.

## Collaboration model

1. Start work from an up-to-date `main`; create a focused branch named `feature/<short-name>`, `fix/<short-name>` or `docs/<short-name>`.
2. Open a Pull Request (PR) against `main`. Do not push directly to `main`.
3. Keep PRs small and reviewable. Separate refactors, behavior changes and cleanup.
4. Link related issues and cross-repository PRs. State the dependency order when more than one repository changes.
5. Do not merge a PR while required CI checks are failing, pending or skipped without an explicit explanation and maintainer approval.
6. Do not delete legacy files, datasets, migrations or operational scripts until their consumers and replacement paths are verified.

## Data and trading safety

- Use real, attributable source data. Never present synthetic or mocked data as live exchange evidence.
- Preserve source, event, receive and processing timestamps where applicable.
- Treat stale, missing, malformed, contradictory or unsupported evidence as unavailable; fail closed.
- Keep secrets out of Git, logs, screenshots, issue reports and CI output. Use environment variables or approved secret stores.
- Keep research and paper-trading paths separate from live execution. No live order path may be added or enabled implicitly.
- Do not add prohibited exchange/provider integrations or duplicate Atlas collectors.
- Account, wallet, API-key and order permissions must follow least privilege. Prefer read-only scopes.

## Required PR evidence

Every behavior-changing PR must include:
- Scope, rationale and affected interfaces/modules.
- Tests covering normal behavior, invalid inputs, stale/missing data and relevant boundaries.
- Exact commands run and their outcomes; distinguish local tests from CI.
- Data-contract and compatibility impact, including downstream consumers.
- Security/trading-safety impact and rollback notes for operational changes.

## Release and integration

- Atlas contract changes must be versioned and documented before downstream adoption.
- Downstream repositories should pin or explicitly declare the Atlas contract version they consume.
- Coordinate rollout: publish and validate Atlas first, then update APEX-Quant and ChartAnalyzer.
- A green CI run is necessary but does not by itself prove production readiness.
