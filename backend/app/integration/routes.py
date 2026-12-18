from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.auth import market_data_access
from app.integration.apex_snapshot import (
    SnapshotContractError,
    analyze_verified_snapshot,
    build_engine_submission,
    verify_apex_snapshot,
)

router = APIRouter(prefix="/api/v1/integration", tags=["integration"])


@router.post("/apex-snapshot/analyze")
def analyze_apex_snapshot(request: Request, envelope: dict[str, Any]):
    """Analyze only the supplied APEX snapshot; never fetch independent market data."""
    market_data_access(request)
    try:
        verified = verify_apex_snapshot(envelope)
        analysis = analyze_verified_snapshot(verified)
        analysis["submission"] = build_engine_submission(verified, analysis)
        return analysis
    except SnapshotContractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
