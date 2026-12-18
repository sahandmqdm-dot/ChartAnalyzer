# ChartAnalyzer â€” Project Control

- Project ID: CHARTANALYZER
- Project root: F:\TradingProjects\ChartAnalyzer
- Governance status: INITIALIZED â€” ACCEPTANCE PENDING
- Baseline: Master Control Report 001, 2026-12-11
- Execution mode: RESEARCH / PAPER INTEGRATION ONLY

## Mission
Manage ChartAnalyzer as an independent chart-analysis platform, including market-data adapters, symbol/timeframe contracts, chart engine, backend API, frontend, risk/research features, runtime reliability, and cross-project snapshot consumption.

## Scope and ownership
ChartAnalyzer Project Control owns project planning, mission decomposition, adapter and API boundaries, test evidence review, and project-level acceptance recommendations. It does not own APEX or Atlas source code, databases, or runtime.

## Architecture areas
- FastAPI backend and API contracts
- Frontend and chart engine
- Market data providers and adapters
- Symbol and timeframe normalization
- APEX immutable snapshot adapter
- Timestamp, hash, and provenance validation
- Risk and backtesting/research modules
- Runtime, security, health checks, and monitoring

## Known baseline and limitations
The Master Control Report 001 records ChartAnalyzer as ACCEPTANCE PENDING. It reports a FastAPI backend, frontend, market-data, risk, backtesting, integration adapter, and an APEX Immutable Snapshot adapter.

The report notes that prior cross-project adapter tests used synthetic fixtures; therefore those tests do not prove a live connection or real shared-snapshot lineage. Treat live integration as unaccepted until a real source-produced immutable snapshot is consumed and independently verified.

A documentation/branch discrepancy is reported: a HANDOFF document names chartanalyzer-next-foundation, while the reported current HEAD is feature/windows-native-runtime. The current checked-out branch and HEAD must be read from Git before any branch-related decision. Do not switch branches or rewrite handoff documents as part of governance initialization.

## Dependencies and boundaries
- ChartAnalyzer owns its code, database, configuration, runtime, tests, and release lifecycle.
- Upstream APEX/Atlas data must arrive through approved versioned adapters and immutable/read-only snapshots.
- No direct database access to another project.
- Preserve original source IDs, snapshot hash, source timestamp, observed timestamp, and availability timestamp.
- ChartAnalyzer must not mint or substitute upstream provenance.

## Safety and change control
- No live trading or order submission.
- Preserve source data and historical reports.
- No service restart or process termination without a separately approved targeted maintenance mission.
- No Git commit or push without explicit user authorization.
- No secrets in code, logs, or documentation.
- No changes outside the approved mission scope.

## Acceptance policy
A PASS requires reproducible tests plus real integration evidence. Synthetic fixtures may validate adapter logic but cannot alone prove operational cross-project connectivity. DEGRADED, BLOCKED, NOT_READY, and UNKNOWN must remain visible.

## Governance documents
- docs/governance/PROJECT_CONTROL.md
- docs/governance/MISSION_REGISTER.md

## Update protocol
Preserve historical handoffs and test reports. Record the checked-out branch, commit identifier, evidence source, and UTC timestamp when performing a future read-only baseline audit.
