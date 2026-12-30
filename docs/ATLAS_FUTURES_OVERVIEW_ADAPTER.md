# ChartAnalyzer Atlas Futures Overview Adapter

## Scope

`AtlasFuturesEventAdapter` is an opt-in, read-only replacement for the Futures overview provider. It consumes Atlas canonical `TICKER` events only; it does not call an exchange API. It accepts fresh, non-backfill events only from the approved confirmation venues Bitget, Gate, KuCoin, MEXC and OKX, preserves the event's `observed_at`, and rejects data older than 90 seconds or any response without a passing embedded Clock Authority ingestion gate. Bybit is deliberately excluded from this approved list. Every accepted ticker must carry an explicit `payload.open_interest_unit`: `BASE_ASSET`, `USD_NOTIONAL`, or `CONTRACTS`. Contract-count values additionally require a positive `contract_size_base`; USD notional is divided by mark price; base quantity is used as-is. Missing or unknown units fail closed. Atlas-side venue adapters must populate these normalized fields from verified exchange contract metadata before the event is eligible for this consumer; the ChartAnalyzer adapter does not infer a contract multiplier.

## Enablement

Set `ATLAS_FUTURES_OVERVIEW_ENABLED=true` in the ChartAnalyzer backend environment, ensure `ATLAS_MARKET_DATA_URL` targets the loopback route `http://127.0.0.1:8766/api/v1/market-data/events`, and configure `ATLAS_READONLY_TOKEN` with a dedicated random read-only Bearer token of at least 32 characters; the adapter refuses to start without it. Restart ChartAnalyzer after configuration. The default remains disabled until the canonical Clock Authority gate is healthy.

The switch affects only `/api/v1/derivatives/overview`. Historical funding/open-interest/long-short data and mark-price candle history still use the existing configured history adapters because those complete historical series are not yet present in Atlas canonical events. Risk-tier and liquidation paths are not authorized by this adapter and remain fail-closed when their provider/snapshot evidence is unavailable.

## Fail-closed state observed during implementation

The stale journal was traced to a duplicate runner writing under the older `Atlas-Ecosystem` project path while the API read `AtlasTrading-Git/runtime/clock_authority.sqlite3`. The canonical runner is now writing to the AtlasTrading-Git database; the duplicate runner was stopped and its old database was preserved.

The latest live Clock Authority ingestion gate is fresh and journal-valid but remains `BLOCKED`: 26,709 journal records verified, cycle age about 40.5 seconds, two accepted independent NTP groups, offset **1,221.23 ms**, uncertainty **413.109 ms**, and stability quorum pending. Windows W32Time still reports Stratum 0 / Local CMOS Clock, no successful last-sync time, and `StartType=Disabled`; direct NTP stripcharts to `ir.pool.ntp.org` and `time.windows.com` respond. An attempt to change the service start mode returned Windows error `service marked for deletion`; read-only SCM/Registry inspection is awaiting device review. The adapter correctly rejects the live API response with `Atlas Clock Authority ingestion gate blocked market-data consumption`. Do not enable the switch until Windows time is synchronized and the independent quorum is below policy limits for a fresh, stable PASS window. Do not weaken the 100 ms threshold or manually step the OS clock during ongoing collection to bypass this finding.

No live execution path, account API, order route, or paper/live mode was changed.


## Provider parity and Open Interest units

The approved external confirmation venues are exactly Bitget, Gate, KuCoin, MEXC and OKX. Venue presence alone is not sufficient: Atlas must attach the explicit OI unit and, for contract counts, the base-asset contract size. Until those fields are verified for a venue/instrument, its events remain unusable by this adapter. This is a market-data normalization gate only; external Futures data remains confirmation evidence and does not authorize risk or execution.
