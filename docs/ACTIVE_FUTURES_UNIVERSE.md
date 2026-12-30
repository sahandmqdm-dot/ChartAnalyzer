# Active Futures Universe Contract

All ChartAnalyzer derivatives API routes accept only:
BTCUSDT, ETHUSDT, ZECUSDT, SOLUSDT, XRPUSDT and NEARUSDT.

The allowlist is enforced before provider access in overview, analysis, funding/open-interest history, risk-tier, risk-estimate, mark-price history, market-structure and liquidation routes.

Spot routes remain a separate market domain. This futures scope does not imply that ChartAnalyzer has switched all derivatives providers to the Atlas canonical event store; that provider unification remains a separate integration task. Unsupported futures symbols are rejected with HTTP 422.
