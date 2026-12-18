# Contributing

## Development workflow

1. Read [Team Workflow](docs/TEAM_WORKFLOW.md) before making changes.
2. Open an issue for substantial features, architecture changes or cross-repository work.
3. Create a focused branch from the latest `main`; do not commit directly to `main`.
4. Keep each PR scoped, documented and independently testable.
5. Run the relevant test, lint, type-check and build commands before requesting review. Record exact outcomes; do not claim checks that were not run.

## Architecture

- AtlasTrading is the canonical market-data source and contract authority.
- This repository consumes Atlas contracts; do not add a competing canonical market-data collector.
- Document API/schema compatibility and coordinate cross-repository changes.

## Security and research integrity

- Never commit credentials, tokens, private keys, account data, runtime databases, logs or local environment files.
- Keep credentials in approved secret stores or environment variables.
- Label mocks and synthetic fixtures. Never describe them as live market evidence.
- Preserve fail-closed handling for invalid, stale or incomplete data.
- Do not introduce or enable live trading/order submission as part of ordinary research or UI work.

## Pull requests

Include a summary, affected components, test evidence, security/safety review, contract impact and rollback notes when relevant. Do not merge with failing or unexplained skipped CI checks.
