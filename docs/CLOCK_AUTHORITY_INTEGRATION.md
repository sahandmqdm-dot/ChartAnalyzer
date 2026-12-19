# ChartAnalyzer Clock Authority Integration

ChartAnalyzer consumes Atlas Clock Authority through the loopback-only read API. The client rejects non-loopback URLs, stale cycles, broken journals, weak/correlated quorums, excessive uncertainty, and any response that attempts to grant PIT or execution permissions.

## Runtime

Start Atlas's Clock Authority collector and read-only status API as documented in AtlasTrading/docs/CLOCK_AUTHORITY_STATUS_API.md. ChartAnalyzer defaults to:

`http://127.0.0.1:8766/api/v1/market-data/clock-authority`

Optional environment variables:

- `ATLAS_CLOCK_AUTHORITY_URL`: exact loopback endpoint only.
- `ATLAS_CLOCK_AUTHORITY_TOKEN` or `CHARTANALYZER_READONLY_TOKEN`: dedicated read-only bearer token, if configured on Atlas.
- `ATLAS_API_TOKEN`: fallback to the main Atlas API token when the dedicated token is not configured.
- `CHARTANALYZER_CLOCK_AUTHORITY_MAX_AGE_SECONDS`: 30-600 seconds; default 180.

## Enforcement

The HTTP dispatcher applies the central gate to market analysis, forecasting, futures scenarios, margin analysis, research, backtests, and holdout operations. It requires the Atlas API's nested ingestion gate, including three consecutive stable quorum cycles; a single passing probe cycle is insufficient. A missing or blocked authority returns HTTP 503 with `TIME_QUALITY_GATE_BLOCKED`; it does not silently fall back to local wall-clock time.

The read-only `/api/raw-candles` endpoint remains available for OHLCV retrieval while analysis is blocked; it returns raw rows, integrity diagnostics, and `timestamp_trust=UNTRUSTED_TIME`. Raw Iran-market endpoints also remain available. These paths do not create a strategy verdict, certify exchange event time, or authorize execution. A passing local clock changes the label to `EXCHANGE_EVENT_TIME_UNVERIFIED` until provider event-time validation is separately implemented.

Clock health is a prerequisite for reliable local receive/ingest timestamps. It is not PIT certification, exchange timestamp validation, strategy edge evidence, risk authorization, or live-trading authorization. All those gates remain independent and fail closed.
