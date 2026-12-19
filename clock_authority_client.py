"""Fail-closed, read-only client for Atlas Clock Authority."""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from math import isfinite
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class ClockAuthorityUnavailable(RuntimeError):
    """Clock evidence is missing, stale, invalid, or blocked."""


ENDPOINT_PATH = "/api/v1/market-data/clock-authority"


def fetch_clock_authority_status(*, url: str | None = None, token: str | None = None,
                                 timeout_seconds: float = 2.5) -> dict:
    endpoint = url or os.getenv(
        "ATLAS_CLOCK_AUTHORITY_URL",
        "http://127.0.0.1:8766/api/v1/market-data/clock-authority",
    )
    bearer = token if token is not None else (
        os.getenv("ATLAS_CLOCK_AUTHORITY_TOKEN")
        or os.getenv("CHARTANALYZER_READONLY_TOKEN")
        or os.getenv("ATLAS_API_TOKEN", "")
    )
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None or parsed.password is not None
        or parsed.query or parsed.fragment or parsed.path != ENDPOINT_PATH
    ):
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_URL_INVALID")
    if bearer and len(bearer) < 32:
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_TOKEN_INVALID")
    if not 0.1 <= timeout_seconds <= 5.0:
        raise ValueError("timeout_seconds must be between 0.1 and 5")

    headers = {"Accept": "application/json", "User-Agent": "ChartAnalyzer-Clock-Authority/1.0"}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    request = Request(endpoint, headers=headers, method="GET")
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=timeout_seconds) as response:
            if response.status != 200:
                raise ClockAuthorityUnavailable(f"CLOCK_AUTHORITY_HTTP_{response.status}")
            raw = response.read(65537)
        if len(raw) > 65536:
            raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_RESPONSE_TOO_LARGE")
        payload = json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        raise ClockAuthorityUnavailable(f"CLOCK_AUTHORITY_HTTP_{exc.code}") from exc
    except (URLError, TimeoutError, OSError):
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_UNREACHABLE") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_INVALID_JSON") from None

    if not isinstance(payload, dict) or payload.get("schema") != "atlas.clock-authority.status.v1":
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_SCHEMA_INVALID")
    for key in ("pit_certified", "pit_gate_passed", "execution_authorized", "live_trading_enabled"):
        if payload.get(key) is not False:
            raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_SAFETY_CONTRACT_INVALID")
    return payload


def require_clock_authority_ready(*, status: dict | None = None,
                                  max_age_seconds: float | None = None) -> dict:
    """Require a fresh, journal-valid, independently corroborated clock cycle."""
    payload = status if status is not None else fetch_clock_authority_status()
    if not isinstance(payload, dict):
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_STATUS_INVALID")
    if any(payload.get(key) is not False for key in (
        "pit_certified", "pit_gate_passed", "execution_authorized", "live_trading_enabled"
    )):
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_SAFETY_CONTRACT_INVALID")

    reasons = payload.get("authority_policy_reasons", [])
    safe_reasons = [str(item)[:80] for item in reasons[:12]] if isinstance(reasons, list) else []
    def blocked(reason: str):
        detail = ",".join(safe_reasons) if safe_reasons else reason
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_BLOCKED:" + detail)

    if (
        payload.get("status") != "AVAILABLE"
        or payload.get("journal_integrity") != "VALID"
        or payload.get("authority_policy_status") != "PASS_FOR_LOCAL_TIMESTAMPING"
        or payload.get("timestamp_ingestion_allowed") is not True
        or payload.get("broken_sequence") is not None
        or isinstance(payload.get("journal_records_verified"), bool)
        or not isinstance(payload.get("journal_records_verified"), int)
        or payload.get("journal_records_verified", 0) < 1
    ):
        blocked("CLOCK_AUTHORITY_NOT_READY")

    ingestion_gate = payload.get("ingestion_gate")
    if (
        not isinstance(ingestion_gate, dict)
        or ingestion_gate.get("status") != "PASS_FOR_LOCAL_TIMESTAMPING"
        or ingestion_gate.get("timestamp_ingestion_allowed") is not True
    ):
        gate_reasons = ingestion_gate.get("reasons", []) if isinstance(ingestion_gate, dict) else []
        safe_gate_reasons = [str(item)[:80] for item in gate_reasons[:8]] if isinstance(gate_reasons, list) else []
        raise ClockAuthorityUnavailable(
            "CLOCK_AUTHORITY_STABILITY_GATE_BLOCKED:"
            + (",".join(safe_gate_reasons) if safe_gate_reasons else "STABILITY_QUORUM_PENDING")
        )

    cycle = payload.get("last_cycle")
    if not isinstance(cycle, dict) or cycle.get("type") != "AUTHORITY_CYCLE":
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_CYCLE_MISSING")
    try:
        recorded_at = datetime.fromisoformat(str(cycle["recorded_at"]).replace("Z", "+00:00"))
        if recorded_at.tzinfo is None or recorded_at.utcoffset() is None:
            raise ValueError
        age = (datetime.now(UTC) - recorded_at.astimezone(UTC)).total_seconds()
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_CYCLE_TIMESTAMP_INVALID") from None
    if max_age_seconds is None:
        try:
            max_age_seconds = float(os.getenv("CHARTANALYZER_CLOCK_AUTHORITY_MAX_AGE_SECONDS", "180"))
        except (TypeError, ValueError, OverflowError):
            raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_MAX_AGE_CONFIG_INVALID") from None
    if not isfinite(max_age_seconds) or not 30.0 <= max_age_seconds <= 600.0:
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_MAX_AGE_CONFIG_INVALID")
    if age < -5.0 or age > max_age_seconds:
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_CYCLE_STALE")

    cycle_policy = cycle.get("policy")
    if (
        not isinstance(cycle_policy, dict)
        or cycle_policy.get("status") != "PASS_FOR_LOCAL_TIMESTAMPING"
        or cycle_policy.get("timestamp_ingestion_allowed") is not True
    ):
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_CYCLE_POLICY_MISMATCH")

    consensus = payload.get("consensus")
    if not isinstance(consensus, dict) or consensus.get("status") != "CONSENSUS":
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_CONSENSUS_MISSING")
    groups, sources, uncertainty = (
        consensus.get("independent_groups"),
        consensus.get("accepted_sources"),
        consensus.get("uncertainty_ms"),
    )
    if (
        isinstance(groups, bool) or not isinstance(groups, int) or groups < 2
        or not isinstance(sources, list)
        or len({item for item in sources if isinstance(item, str)}) < 2
        or isinstance(uncertainty, bool) or not isinstance(uncertainty, (int, float))
        or not isfinite(float(uncertainty)) or float(uncertainty) > 100.0
    ):
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_CONSENSUS_QUALITY_INVALID")

    observations = payload.get("observations")
    accepted = set(item for item in sources if isinstance(item, str))
    verified = [
        item for item in observations
        if isinstance(item, dict)
        and item.get("source_id") in accepted
        and item.get("independence_verified") is True
        and isinstance(item.get("independence_group"), str)
        and item.get("independence_group")
    ] if isinstance(observations, list) else []
    if len(verified) < 2 or len({item["independence_group"] for item in verified}) < 2:
        raise ClockAuthorityUnavailable("CLOCK_AUTHORITY_INDEPENDENCE_EVIDENCE_INSUFFICIENT")
    return payload


def dashboard_clock_status() -> dict:
    """Return display-safe diagnostics; failure is data, never an exception to UI."""
    try:
        payload = fetch_clock_authority_status()
        try:
            require_clock_authority_ready(status=payload)
            state = "READY_FOR_LOCAL_TIMESTAMPING"
        except ClockAuthorityUnavailable as exc:
            state = "UNTRUSTED_TIME"
            payload = dict(payload)
            payload["client_gate_reason"] = str(exc)[:240]
        reasons = list(payload.get("authority_policy_reasons", []))
        if payload.get("client_gate_reason"):
            reasons.append(payload["client_gate_reason"])
        gate = payload.get("ingestion_gate", {})
        if isinstance(gate, dict):
            gate_reasons = gate.get("reasons", [])
            if isinstance(gate_reasons, list):
                reasons.extend("INGESTION_GATE:" + str(item)[:100] for item in gate_reasons[:8])
        return {
            "state": state,
            "authority_policy_status": payload.get("authority_policy_status"),
            "ingestion_gate_status": gate.get("status") if isinstance(gate, dict) else "UNAVAILABLE",
            "reasons": reasons,
            "journal_integrity": payload.get("journal_integrity"),
            "last_cycle": payload.get("last_cycle"),
            "timestamp_ingestion_allowed": (
                isinstance(gate, dict) and gate.get("timestamp_ingestion_allowed") is True
            ),
            "pit_certified": False,
            "execution_authorized": False,
            "live_trading_enabled": False,
        }
    except ClockAuthorityUnavailable as exc:
        return {
            "state": "UNTRUSTED_TIME",
            "authority_policy_status": "UNAVAILABLE",
            "reasons": [str(exc)[:160]],
            "journal_integrity": "UNAVAILABLE",
            "last_cycle": None,
            "timestamp_ingestion_allowed": False,
            "pit_certified": False,
            "execution_authorized": False,
            "live_trading_enabled": False,
        }
