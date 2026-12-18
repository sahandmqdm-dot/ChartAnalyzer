# Quant Platform System Integration Contract v1

## Repository boundary
APEX-Quant, Atlas and ChartAnalyzer remain three independent repositories and deployable services. This contract standardizes their read-only integration; it does not merge source trees or Git histories.

## Authorities and data flow
- APEX owns immutable InputSnapshot identity, canonical payload hash and PIT acceptance.
- Atlas exports source evidence and consumes the exact APEX snapshot for specialist analysis; it must not refetch replacement market data during snapshot analysis.
- ChartAnalyzer verifies and analyzes only the supplied APEX snapshot at its integration endpoint.
- Evidence IDs, source/provider IDs, source event keys, observed_at and available_at are source-derived. Missing provenance causes abstention/rejection.
- Hash equality establishes payload integrity, not exchange authenticity.

## Health contract
Schema: quant-platform.service-health.v1 (APEX schemas directory).
Atlas endpoint: GET /api/v1/platform/health (bearer-token protected).
ChartAnalyzer endpoint: GET /api/v1/health.
APEX health endpoint: GET /health on 127.0.0.1:8787 (read-only). It reports status=ok only when safety, PIT store and collector are healthy; otherwise it reports degraded. Atlas defaults APEX_HEALTH_URL to http://127.0.0.1:8787/health and maps degraded to DEGRADED, not ONLINE.

## Health semantics

The contract distinguishes service reachability from operational readiness:
- `service_status` is `ONLINE` only when Atlas, APEX and ChartAnalyzer each return a valid healthy 2xx JSON response; it is `OFFLINE` when all configured services are offline, and otherwise `DEGRADED`.
- `operational_readiness` is `READY` only when all required data-quality, specialist-validation, risk-gate and paper-execution checks are certified.
- `overall_status` is `OFFLINE` when service status is offline; it is `ONLINE` only when service status is online and there are no operational blockers; otherwise it is `DEGRADED`.
- Therefore all three HTTP services can be reachable while the platform remains `DEGRADED` and `BLOCKED` for research/operational readiness.

The health aggregator uses short bounded timeouts and never creates or modifies project data. A running process alone is not evidence of healthy collection: persisted worker state, successful latest collection, and archive status are checked separately.
## Safety
- READ_ONLY_RESEARCH_PAPER only.
- execution_authorized=false and order_routes_available=false.
- No exchange order, wallet, credential or live execution endpoint is introduced.
- Atlas API remains loopback-bound by default. Remote access requires the existing token + TLS + private-network controls.
- No API key or token may be embedded in frontend code, schemas or logs.

## Operational limitation

The health aggregator probes Atlas, APEX and ChartAnalyzer. APEX `/health` is exposed at `127.0.0.1:8787` and reports `status=ok` only when safety, the read-only PIT store and collector are healthy. The platform readiness gate is stricter: current blockers may include `DATA_QUALITY_NOT_CERTIFIED`, `SPECIALIST_MODELS_NOT_VALIDATED`, `RISK_GATE_NOT_CERTIFIED` and `PAPER_EXECUTION_NOT_READY`. These blockers must not be bypassed by changing health labels. APEX worker/data-collector readiness is determined from persisted status evidence, not process presence alone; stale or failed collection remains degraded.
