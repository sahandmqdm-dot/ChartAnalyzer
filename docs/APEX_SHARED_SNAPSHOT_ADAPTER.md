# APEX Immutable Snapshot Adapter

## Endpoint

POST /api/v1/integration/apex-snapshot/analyze

The endpoint is protected by the existing market_data_access guard and
accepts the serialized APEX InputSnapshot envelope. It does not call an
exchange provider, refresh candles, or fall back to ChartAnalyzer's configured
market-data provider. The only market input is the request body.

## Validation boundary

The adapter verifies:

- Schema version apex.shared-market.v1 and CRYPTO_FUTURES domain.
- Canonical payload_json and APEX snapshot_id by reconstructing the same
  identity document used by InputSnapshot.calculate_id.
- Exact SHA-256 payload content hash returned to the caller.
- Atlas source-manifest hash by reconstructing the original Atlas export.
- Source manifest scope, provider, symbol, timeframe and as-of consistency.
- One-to-one source evidence IDs and APEX input IDs.
- Provider, source-row key, raw payload hash, timestamp precision, and
  observed/available/received clock ordering and cutoff.
- Candle symbol, timeframe, provider, timestamp and OHLCV invariants.
- Binance provider rejection under the project data-source policy.
- Request size and candle-count bounds.

The endpoint rejects malformed or incomplete snapshots with HTTP 422. It
does not repair timestamps, synthesize evidence IDs, or fetch replacement data.

## Output

The response includes the exact snapshot_id and snapshot_content_hash,
scope, candle count, latest close, price change over the supplied candle range,
volume sum, and the current Mark/Index/Funding/Open Interest values. Because
this first shared payload carries a single derivatives observation rather than
historical derivatives series, the response explicitly reports
insufficient_history_single_snapshot_only. trade_action is always null.

## Current limitations

- The endpoint now emits a provenance-bound APEX EngineSubmission with a
  conservative WAIT action. It is descriptive research output, not a
  directional strategy signal or an order instruction.
- Atlas currently preserves Bybit ticker response time as provider availability
  but has no independent field observation time for Mark/Index/Funding/OI.
  Those fields remain PIT-ineligible and strict Atlas export rejects them.
- Bybit risk tiers currently have no authoritative observation timestamp and
  remain PIT-ineligible.
- The cross-project smoke test uses deterministic synthetic fixtures. It proves
  schema/hash interoperability only, not live exchange provenance or production
  service-to-service connectivity.
- Atlas's shared API now exposes a protected snapshot-analysis route that
  invokes its existing 15-specialist pipeline and returns a provenance-bound
  aggregate EngineSubmission. APEX's fan-out client parses and validates both
  submissions against the source manifest and runs a shared-source-row
  independence audit. Real TCP deployment remains unverified. Cross-engine
  voting remains disabled pending live PIT data and consensus policy.

## Verification

tests/test_apex_snapshot_integration.py covers valid envelope verification,
identity tampering, late receive timestamps, input/evidence clock mismatch,
Binance rejection, and the authenticated integration route.

## Latest verification (2026-12-08)

The ChartAnalyzer backend suite collected 221 tests: 220 passed and 1 skipped.
Ruff passed on the changed integration module, router and integration tests.
A synthetic cross-project smoke test confirms the ChartAnalyzer consumer and
Atlas consumer accept the same APEX serialized envelope and reproduce the
same snapshot identity/content hash. Both API routes returned EngineSubmission
objects accepted by APEX CrossEngineContract; the independence audit detected
shared source rows without double-counting them. ChartAnalyzer remains
descriptive (WAIT proposal, trade_action=None); this is not production TCP proof.


Final verification remains 220 passed / 1 skipped (221 collected) for the
backend suite. The suite was run after the shared-snapshot bridge changes.


## Explicit read-only response contract (2026-12-08)

The APEX snapshot analysis endpoint now returns execution_mode=READ_ONLY_RESEARCH,
execution_authorized=false, order_routes_available=false and trade_action=null.
The route tests assert all four values. The APEX fan-out consumer requires the
same explicit safety values from ChartAnalyzer and rejects omitted/null flags.
Full backend suite: 220 passed, 1 skipped (221 collected); Ruff passed on the
changed integration module and tests.
