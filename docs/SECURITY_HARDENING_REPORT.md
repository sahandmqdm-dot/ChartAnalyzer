# Security Hardening Report - ChartAnalyzer (2026-12-14)

STATUS: COMPLETED (see Remaining Risks)

## Changes
- `backend/app/market_data/liquidation_routes.py`: `csrf_check()` enforced on POST /liquidations/start and DELETE /liquidations/stop (after `current_user`, so unauthenticated -> 401, bad/missing CSRF -> 403).
- `frontend/src/main.tsx`: start/stop calls now send `X-CSRF-Token` (same pattern as logout). Without this the UI would break.
- `backend/app/session_revocation.py` (new): durable revocation store, stdlib SQLite, stores only HMAC(app_secret, sid) + expiry; expired rows pruned on write; fail-closed on read errors; no tokens/ids logged.
- `backend/app/auth.py`: `_verify` also checks the durable store; `revoke_session` now returns success only after the durable write succeeds. It can validate a signed session while bypassing existing revocation checks solely for a retry. In-memory set is updated only after persistence succeeds. TTL/cookies/SameSite unchanged.
- `backend/app/main.py`: logout returns HTTP 503 and keeps the session cookie when durable revocation fails; it no longer reports a successful logout that may be undone by a restart.
- `backend/tests/test_auth.py`: added regression coverage proving failed persistence returns 503 and leaves the session available for retry.
- `backend/app/settings.py`: optional `SESSION_REVOCATION_DB` (default `<repo>/runtime/session_revocations.sqlite3`).
- `backend/tests/*`: 5 CSRF tests, 6 revocation/restart tests; `conftest.py` autouse fixture isolates the store per test.
- `.env.example`: commented `SESSION_REVOCATION_DB`.
- No DB migration, no PostgreSQL schema change.

## Backups
`backups/security-hardening-20261214-015120/` (gitignored)

## Tests (independent continuation verification)
- auth + liquidation routes: 37 passed, including the new failed-persistence logout regression.
- `python -m compileall -q app tests`: passed.
- Ruff on `app/auth.py` and `app/main.py`: passed. Ruff on `tests/test_auth.py` reports 3 pre-existing unused `noqa` directives; not auto-fixed.
- Full backend suite was attempted with the active system Python 3.12, but `pytest-asyncio` is not installed (`asyncio_mode` is an unknown pytest option). Async tests therefore fail at collection/execution with “async functions are not natively supported”; this is an environment/dependency gap, not a verified application regression. The earlier Claude-reported 259-pass result was not reproducible in this interpreter and remains unverified here.
- Frontend start/stop requests were inspected and already send `X-CSRF-Token`; no frontend edit was needed in this continuation.

## Remaining risks
- Store is a local file: with Docker, backend has no persistent volume -> revocations lost on container *recreate* (survive plain restart). Mount a volume and set SESSION_REVOCATION_DB.
- Multiple backend replicas would not share the SQLite file (single-instance assumption).
- If persisting at logout fails, the API returns 503, keeps the session cookie, and does not claim logout succeeded; the user can retry after storage recovery.
- Fail-closed means a broken/unwritable store logs everyone out.
- Follow-up: perform a complete route-level CSRF review before production. The continuation scan found `POST /risk-estimate` is calculation-only, backtest is a read-only GET, and `/apex-snapshot/analyze` is analysis-only behind `market_data_access`; these were not classified as state-changing endpoints in this pass.
- Passing tests do not verify production security (cookies Secure/HTTPS, reverse proxy, secrets).
