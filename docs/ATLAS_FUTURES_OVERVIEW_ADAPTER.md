# ChartAnalyzer Atlas Futures Overview Adapter

## Scope

`AtlasFuturesEventAdapter` is an opt-in, read-only replacement for the Futures overview provider. It consumes Atlas canonical `TICKER` events only; it does not call an exchange API. It accepts fresh, non-backfill Bitget, Gate, KuCoin, MEXC and OKX events, preserves the event's `observed_at`, and rejects data older than 90 seconds or any response without a passing embedded Clock Authority ingestion gate. Bybit and Binance are not in the approved external-confirmation venue set.

## Open-interest normalization contract

The adapter's canonical `open_interest` is always expressed in **base-asset quantity**. The upstream producer must normalize each venue's documented source field and attach `open_interest_unit`; the consumer never infers units from magnitude or from a generic field name. The accepted provider/unit matrix is deliberately narrow:

| Venue | Official public source field | Source unit | Canonical producer metadata | Required contract metadata |
|---|---|---|---|---|
| Bitget | UTA `openInterest` (v3) or classic `size` (v2) | Base currency / coin quantity | `BASE_ASSET` | None |
| Gate | Futures ticker `open_interest` | Contracts | `CONTRACTS` | `contract_size_base` from the same USDT contract's `quanto_multiplier`; only verified direct linear contracts |
| KuCoin | Futures OI endpoint `openInterest` | Unit is not explicit in the endpoint response schema | **Blocked** | No unit is accepted until endpoint-level evidence or producer conformance proves the unit; only then may matching active-contract `multiplier` be used, with `quoteCurrency=USDT`, `settleCurrency=USDT`, `isInverse=false`, `expireDate=null`, and Open status |
| MEXC | Futures ticker `holdVol` | Contracts | `CONTRACTS` | `contract_size_base` from matching contract detail `contractSize` |
| OKX | Public OI `oiCcy` | Base currency | `BASE_ASSET` | None; do not substitute `oiUsd` because its USD denomination is not guaranteed to match a USDT mark-price basis |

The allowlist is based on the official API documentation: [Bitget derivatives market data](https://www.bitget.com/docs/catalog/market/derivatives), [Gate API v4 futures](https://www.gate.com/docs/developers/apiv4/en/futures/), [KuCoin futures OI](https://www.kucoin.com/docs-new/rest/ua/get-futures-open-interset) and [contract specifications](https://www.kucoin.com/docs-new/rest/futures-trading/market-data/get-all-symbols), [MEXC ticker](https://www.mexc.io/api-docs/futures/market-endpoints/get-ticker-contract-market-data) and [contract detail](https://www.mexc.io/api-docs/futures/market-endpoints/get-contract-info), and [OKX public OI](https://www.okx.com/docs-v5/en/?language=shell).

**Important limitation:** the KuCoin OI endpoint schema itself does not explicitly state the unit in its response-field description. The contracts interpretation is corroborated by KuCoin's published futures contract details, but production producer conformance must still be verified against the exact active contract metadata and symbol. These tests use documented synthetic fixtures; they do not prove that a running Atlas producer currently emits correct metadata. Missing or venue-incompatible units, or missing/invalid contract multipliers, fail closed. Gate's `open_interest` is a contract count and must never be multiplied directly by mark price. OKX `oiUsd` is intentionally not accepted as the canonical base-quantity input; use `oiCcy` instead to avoid silently mixing USD notional with a USDT-denominated mark price.


## Read-only Atlas producer source audit (2026-12-30)

A source-only inspection of the isolated Atlas market-events PR #10 worktree found:

- **Bitget:** `fetch_current_derivatives_metrics` reads the v2 ticker's `holdingAmount`. Bitget documents this field as current positions in base coin, so it is a candidate source for `BASE_ASSET`. The current method returns the numeric field without attaching the canonical OI unit metadata; the producer contract still needs to emit it explicitly.
- **OKX:** `fetch_current_derivatives_metrics` currently evaluates `oiCcy or oi`. OKX documents `oiCcy` as base-currency quantity but `oi` as number of contracts. Falling back from a missing `oiCcy` to `oi` silently changes units and is not safe for a base-quantity consumer. A future producer fix must either require `oiCcy` or convert `oi` with verified instrument contract metadata and emit explicit unit provenance.
- **Gate, KuCoin and MEXC:** no dedicated exchange market-data adapter modules were present in the inspected Atlas PR #10 worktree. Their ChartAnalyzer venue allowlist entries are therefore contract support only, not evidence that Atlas currently produces their OI events.

This was a read-only source audit; no collector or producer was modified. These findings do not establish the behavior of a running collector or live exchange response. Until producer-side normalization and metadata are implemented and tested, the consumer's fail-closed checks remain mandatory.

## Enablement

Set `ATLAS_FUTURES_OVERVIEW_ENABLED=true` in the ChartAnalyzer backend environment, ensure `ATLAS_MARKET_DATA_URL` targets the loopback route `http://127.0.0.1:8766/api/v1/market-data/events`, and configure `ATLAS_READONLY_TOKEN` with a dedicated random read-only Bearer token of at least 32 characters; the adapter refuses to start without it. Restart ChartAnalyzer after configuration. The default remains disabled until the canonical Clock Authority gate is healthy.

The switch affects only `/api/v1/derivatives/overview`. Historical funding/open-interest/long-short data and mark-price candle history still use the existing configured history adapters because those complete historical series are not yet present in Atlas canonical events. Risk-tier and liquidation paths are not authorized by this adapter and remain fail-closed when their provider/snapshot evidence is unavailable.

## Fail-closed state observed during implementation

The stale journal was traced to a duplicate runner writing under the older `Atlas-Ecosystem` project path while the API read `AtlasTrading-Git/runtime/clock_authority.sqlite3`. The canonical runner is now writing to the AtlasTrading-Git database; the duplicate runner was stopped and its old database was preserved.

The latest live Clock Authority ingestion gate is fresh and journal-valid but remains `BLOCKED`: 26,709 journal records verified, cycle age about 40.5 seconds, two accepted independent NTP groups, offset **1,221.23 ms**, uncertainty **413.109 ms**, and stability quorum pending. Windows W32Time still reports Stratum 0 / Local CMOS Clock, no successful last-sync time, and `StartType=Disabled`; direct NTP stripcharts to `ir.pool.ntp.org` and `time.windows.com` respond. An attempt to change the service start mode returned Windows error `service marked for deletion`; read-only SCM/Registry inspection is awaiting device review. The adapter correctly rejects the live API response with `Atlas Clock Authority ingestion gate blocked market-data consumption`. Do not enable the switch until Windows time is synchronized and the independent quorum is below policy limits for a fresh, stable PASS window. Do not weaken the 100 ms threshold or manually step the OS clock during ongoing collection to bypass this finding.

No live execution path, account API, order route, or paper/live mode was changed.


## Provider parity and Open Interest units

The approved external confirmation venues are exactly Bitget, Gate, KuCoin, MEXC and OKX. Venue presence alone is not sufficient: Atlas must attach the explicit OI unit and, for contract counts, the base-asset contract size. Until those fields are verified for a venue/instrument, its events remain unusable by this adapter. This is a market-data normalization gate only; external Futures data remains confirmation evidence and does not authorize risk or execution.
