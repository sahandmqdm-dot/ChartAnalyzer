# DATA SOURCE & SNAPSHOT FLOW AUDIT 001
Date: 2026-12-11 (Asia/Tehran)
Mode: Read-only source/config/runtime evidence review
Scope: APEX-Quant, Atlas Trading, ChartAnalyzer
No source, database, runtime configuration, process, or order route was modified.

## Executive findings
- APEX owns the shared immutable snapshot contract: apex.shared-market.v1.
- APEX SnapshotFanout sends the same serialized envelope to Atlas and ChartAnalyzer; both return EngineSubmissions validated against the same snapshot.
- Latest persisted APEX live-fanout report observed: 2026-12-10T22:10:48Z; source_provider=okx; status=ACCEPTED; 68 evidence items; PIT persisted; hash and contract valid; Atlas and ChartAnalyzer submissions valid; independence audit valid; errors=[].
- The same report explicitly says cross_engine_voting_enabled=false, risk_tiers_present=false, execution_authorized=false, order_routes_available=false. ACCEPTED means contract/fanout acceptance, not trade/risk approval.
- Atlas and ChartAnalyzer each have independent direct market-data adapters in addition to their read-only APEX snapshot consumer. Those independent feeds must not be blended with APEX evidence or counted as independent votes unless lineage proves independent source rows and timestamps.

## Provider matrix — code capability vs configured selection
| Project | Provider | Instrument / data role | Evidence / current selection |
|---|---|---|---|
| APEX | OKX | Futures snapshot source through Atlas read-only collect endpoint | Latest live-fanout report names OKX |
| APEX | Bitget | Direct public USDT futures ingestion path | Supported by PublicFuturesEvidenceCollector; current runtime selection not independently confirmed |
| APEX | Gate.io | Direct public USDT futures ingestion path | Supported by PublicFuturesEvidenceCollector; last saved Gate reference is stale (2026-12-09), lacks order book and risk tiers, and fanout_performed=false |
| Atlas | Nobitex | Spot OHLCV / market data | Loaded runtime config: nobitex_spot |
| Atlas | OKX | Linear perpetual futures; source-timestamped snapshot, mark/index/funding/OI/candles | Loaded runtime config: okx; APEX collect route is explicitly OKX |
| Atlas | Bitget | Public USDT perpetual futures adapter | Code present; not selected by main runtime config inspected |
| Atlas | Bybit | Public spot/linear adapters and risk-tier/funding observations | Code present; not selected by main runtime config inspected |
| Atlas | Ramzinex | Spot ticker/pairs/order-book style data | Code present; no verified historical OHLCV capability (fetch_ohlcv raises NotImplementedError) |
| ChartAnalyzer | Nobitex | Spot OHLCV | Project .env loaded: nobitex_spot |
| ChartAnalyzer | Bybit | Optional spot OHLCV and linear futures adapters | Registry/config supported; not selected in inspected .env |
| ChartAnalyzer | OKX | Linear futures overview/history/mark-price | Project .env loaded: okx_linear |
| ChartAnalyzer | Binance | Legacy adapter class exists in futures.py | Not exposed by futures_registry; project policy prohibits Binance in APEX/Atlas shared-source path. Confirm removal/quarantine policy separately; do not infer active use from class presence. |

## Verified data paths
1. APEX source acquisition:
   - APEX_MARKET_DATA_PROVIDER supports bitget, gate, or okx.
   - bitget/gate instantiate PublicFuturesEvidenceCollector directly.
   - okx uses AtlasEvidenceCollector against a loopback-only Atlas API endpoint.
   - Atlas /api/v1/research/apex-snapshot/collect is GET-only/read-only and explicitly assembles OKX source evidence.
2. APEX shared fan-out:
   - SnapshotFanout serializes one InputSnapshot envelope.
   - Same envelope is posted to Atlas /api/v1/research/apex-snapshot/analyze and ChartAnalyzer /api/v1/integration/apex-snapshot/analyze.
   - Both consumers verify schema, content hash, symbol/domain/timeframe, source manifest, input identity and timezone-aware PIT timestamps.
   - ChartAnalyzer integration route states it analyzes only the supplied APEX snapshot and never fetches market data in that route.
3. Atlas -> ChartAnalyzer:
   - Atlas has a separate GET-only ChartAnalyzerClient for health and derivatives overview. This is an independent service query, not proof that ChartAnalyzer's returned values are part of the APEX snapshot.
4. Direct research paths:
   - Atlas has provider adapters and a futures OHLCV router that validates source/provider match, symbol, timeframe, duplicate/future timestamps, OHLCV bounds and freshness; it never mixes provider batches.
   - ChartAnalyzer has its own provider registries for spot and futures. Its APEX integration route is separate and read-only.

## Timestamp and provenance rules observed in code
- APEX envelope includes as_of, created_at, and per-input observed_at / available_at.
- APEX cross-engine contract validates received_at, observed_at and available_at against the snapshot cutoff and source manifest.
- Atlas and ChartAnalyzer require timezone-aware timestamps, verify snapshot identity/hash, reject duplicate inputs, future/out-of-scope candles, provider mismatches and invalid lineage.
- Atlas source export uses atlas.evidence-export.v1 and includes source provider, canonical JSON, content hash, execution_mode=READ_ONLY_RESEARCH, execution_authorized=false and order_routes_available=false.
- APEX wraps accepted Atlas evidence into apex.shared-market.v1; the APEX identity includes canonical payload and input provenance.

## Critical gaps / acceptance blockers
1. Latest successful fanout has risk_tiers_present=false. Do not treat the two valid engine submissions as risk-complete.
2. cross_engine_voting_enabled=false. Current result is evidence fanout/validation, not a voting/consensus authorization.
3. Last saved Gate reference is old and explicitly lacks order book and risk tiers; do not present Gate as currently healthy or complete.
4. APEX runtime collector status file timestamp and live-fanout report are historical snapshots. They are not continuous freshness proof. Re-query before any operational decision.
5. Runtime APEX provider environment was not exposed by the inspected status files; OKX is confirmed as the latest report source, not necessarily a permanent configured default.
6. Atlas main config selection and adapter availability differ: Bitget/Bybit modules exist but main settings select Nobitex spot and OKX futures. Ramzinex is ticker-only.
7. ChartAnalyzer has a Binance futures adapter class outside the configured futures registry. Static presence is not proof of active routing, but policy/unused-code review is required.
8. Provider overlap across the three systems creates duplicate-evidence risk. Same OKX observation, or the same APEX snapshot forwarded to both engines, must be grouped under one evidence family/source-row lineage; two engine responses do not create two independent market observations.

## Required acceptance tests — next stage
- Build a deterministic provider-to-field matrix for ticker, OHLCV, order book, mark, index, funding, OI, risk tiers, contract specs and timestamps.
- For each snapshot, assert provider equality across envelope, payload candles, source manifest and evidence provenance.
- Assert source_timestamp <= observed_at <= available_at <= as_of (with documented semantics; do not collapse source time and receive time).
- Assert identical snapshot_id and payload hash at APEX, Atlas and ChartAnalyzer; record exact response hashes.
- Assert duplicate source_row_key or identical raw payload hash cannot increase independent-family vote count.
- Assert missing/stale risk tiers keep risk status NOT_READY and cannot be promoted by a valid analysis response.
- Assert APEX fanout accepted != cross-engine voting enabled != risk authorized != execution authorized.
- Use synthetic fixtures for negative cases first; no live orders and no provider data writes.

## Evidence files inspected
- APEX: apex_quant/source_ingest.py, public_futures_ingest.py, atlas_adapter.py, snapshot_fanout.py, cross_engine.py; runtime/live-fanout-report.json, collector-worker-status.json, gate-reference-status.json, integration-smoke-report.json.
- Atlas: atlas/config.py, api/app.py, market_data/{okx_snapshot,okx,bitget,bybit,nobitex,ramzinex,router,registry}.py, integrations/{apex_snapshot,chartanalyzer}.py.
- ChartAnalyzer: backend/app/settings.py, market_data/{registry,futures_registry,provider,futures}.py, integration/{routes,apex_snapshot}.py.

## Decision
Status: DEGRADED / ACCEPTANCE PENDING.
The immutable APEX snapshot fan-out path is implemented and has a persisted successful report, but risk tiers are absent in that report and cross-engine voting remains disabled. Preserve read-only operation. No live trading or risk authorization is approved by this audit.


## Follow-up verification — 2026-12-14

- Runtime health re-check: ChartAnalyzer health returned ok; Atlas shared API returned online with dry_run=true and live_trading_enabled=false; APEX health returned paper_only=true, live_orders_enabled=false, execution_authorized=false, and order_routes_available=false.
- Current ChartAnalyzer Spot registry supports Nobitex, Bybit, and Atlas Gateway; current futures registry supports Bybit Linear and OKX Linear.
- The liquidation collector and route accept Bybit Linear only. The heatmap and cluster route parameter types reject binance_usdm_futures.
- Legacy Binance adapter implementations remain physically present in source files and historical tests, but are not exposed by active provider registries. The stale frontend Binance heatmap option was removed in this follow-up.
- This is a source/configuration boundary finding, not a claim that every legacy Binance class has been deleted. A later dedicated removal migration must update legacy adapter tests and historical fixtures without touching unrelated uncommitted work.
- APEX readiness remains PAPER_RESEARCH_READY_WITH_LIMITATIONS; observed common 168h reference-feed coverage was 46.82%, below the 98% acceptance threshold. Account-bound Futures Risk evidence is not certified; cross-engine voting and live execution remain disabled.
