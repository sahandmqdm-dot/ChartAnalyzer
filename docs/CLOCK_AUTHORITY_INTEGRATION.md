# ChartAnalyzer — Central Clock Authority Consumer

ChartAnalyzer consumes Atlas as the single source of clock-health decisions. It does not substitute its local wall clock or a private calibration result for Atlas's authority.

## Configuration

- `ATLAS_CLOCK_AUTHORITY_URL` defaults to `http://127.0.0.1:8766/api/v1/market-data/clock-authority`.
- `ATLAS_CLOCK_AUTHORITY_TOKEN` may be set explicitly; otherwise the existing `ATLAS_READONLY_TOKEN` is used for this read-only status route.
- Atlas accepts the existing ChartAnalyzer read-only integration credential only on the Clock Authority status endpoint.

## Enforcement and display

Before an Atlas candle request, the adapter requires:

- response schema `atlas.clock-authority.status.v1`;
- authority state `AVAILABLE` and journal integrity `VALID`;
- policy `PASS_FOR_LOCAL_TIMESTAMPING`;
- `timestamp_ingestion_allowed=true` and consensus `CONSENSUS`;
- PIT certification, execution authorization and live-trading flags all false.

A blocked or unavailable authority prevents candle ingestion. The API exposes the status at `GET /api/v1/system/clock-authority`. The dashboard refreshes it periodically and shows source offset, RTT, uncertainty, independence, drift, failures and gate state.

## Current state

The Atlas endpoint is reachable and the journal is valid, but the latest authority policy is BLOCKED. NTP sources timed out; HTTPS observations are not yet independence-verified; Windows synchronization is stale. ChartAnalyzer therefore blocks Atlas candle ingestion until a valid independent consensus is established.

This integration does not certify PIT, approve risk or enable order execution.
