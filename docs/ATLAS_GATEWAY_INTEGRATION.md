# Central Atlas Gateway — ChartAnalyzer Spot Consumer

## Purpose

ChartAnalyzer consumes Nobitex Spot OHLCV from the central Atlas read-only gateway instead of maintaining a parallel market-data collector. The adapter remains configurable for standalone deployments; the active local runtime is set to `atlas_gateway_spot`, with `nobitex_spot` retained as a rollback provider.

## Configuration

Set these environment variables in the ChartAnalyzer process:

- `MARKET_DATA_PROVIDER=atlas_gateway_spot`
- `ATLAS_GATEWAY_URL=http://127.0.0.1:8773`
- `ATLAS_GATEWAY_TOKEN=<same random token configured in the Atlas gateway process>`

The token must be at least 32 characters. This is separate from ATLAS_READONLY_TOKEN, which remains reserved for the existing Atlas-to-ChartAnalyzer read-only integration routes. Never put it in source code, logs, shell command arguments, or version control. Keep the gateway bound to loopback. The current prototype is not intended for LAN or public exposure.

## Data contract

The adapter consumes `GET /v1/candles` and validates:

- venue is `nobitex` and product is `SPOT`;
- requested symbol and resolution match the response;
- the Atlas schema version is supported;
- the gateway declares read-only, no risk authorization and no order submission;
- quality is `HEALTHY`;
- source/receive/process clocks are present and ordered;
- evidence is PIT-eligible;
- latest data is fresh for current-candle requests.

Historical requests use bounded cursor pagination with `start_ms`, `end_ms`, and `before_ms`. Historical freshness is not confused with current-feed freshness, but provenance is still mandatory. Missing or unordered clocks cause a fail-closed provider error.

## Supported Spot resolutions

The adapter maps the ChartAnalyzer timeframe vocabulary to Atlas resolutions: 1m, 5m, 15m, 30m, 1h, 4h, 6h, 12h, 1d and 3d. Actual availability depends on what Atlas has collected and persisted.

## Important boundary

This adapter is Spot-only. It must not be used for Nobitex Margin/تعهدی, linear perpetuals, liquidation-price inputs or Futures risk. Those products require their own canonical product identity and verified source feeds. APEX must not consume Spot snapshots as Futures evidence.

## Activation checklist

1. Start Atlas gateway on the same host as ChartAnalyzer.
2. Provision the same random read-only bearer token to both processes without logging it.
3. Verify `GET /health` reports READY.
4. Verify authenticated `GET /v1/candles` returns fresh, PIT-eligible Nobitex Spot data.
5. Set ChartAnalyzer provider to `atlas_gateway_spot` only after the above checks.
6. Run the ChartAnalyzer backend tests and verify the chart API returns `provider=atlas_gateway_spot`.
7. Keep the direct Nobitex provider available for rollback until operational parity is demonstrated.

The local `.env` is configured for `MARKET_DATA_PROVIDER=atlas_gateway_spot` and `ATLAS_GATEWAY_URL=http://127.0.0.1:8773`. The ChartAnalyzer backend was restarted with this configuration. Authenticated API requests for BTCIRT, ETHIRT, SOLIRT and XRPIRT 1m candles returned HTTP 200 with `provider=atlas_gateway_spot` and closed candles; the gateway validated source-row lineage and PIT eligibility. Direct Nobitex remains available for rollback. Durable PostgreSQL persistence is still disabled and is tracked separately.


## Verified source-row lineage (2026-12-12)

The adapter now fails closed unless every returned candle row carries all of the following:

- `provider=nobitex.public.api` and `origin=LIVE_RESPONSE`;
- Atlas `source_row_key` matching the canonical Nobitex/symbol/resolution/candle-time key;
- `lineage_verified=true` and `provenance_verified=true`;
- `observed_at`/`observed_at_ms` matching the exchange candle event/open time;
- `available_at`/`available_at_ms` matching the first observation of that exact payload version;
- ordered, timezone-aware event/availability/receive/process clocks.

The evidence envelope must declare `timestamp_basis=EXCHANGE_EVENT`, and its `source_row_keys` must exactly match the rows. The Atlas source-row key is a stable canonical key derived by Atlas; it is not an exchange-assigned message ID. The adapter verifies the canonical key and the row's provenance before constructing ChartAnalyzer Candle objects.

## Validation evidence

- Live loopback integration against the active Atlas Gateway on `127.0.0.1:8773`: **5 BTCIRT 1m candles accepted**, after row-level lineage and event-time checks.
- ChartAnalyzer full backend test suite: passed (one skipped); Ruff on the changed adapter/tests and Python compileall passed.
- Frontend production build: passed.
- Runtime provider configuration remains unchanged; `nobitex_spot` remains the default. This validation does not claim that the deployed ChartAnalyzer service has switched providers.
