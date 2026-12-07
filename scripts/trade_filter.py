"""Independent, fail-closed execution-safety filter for Athena Radar discoveries.

This module never changes Radar scores/ranks and never removes discoveries.
Missing licensed market-microstructure or official exchange observations block
paper eligibility; daily OHLCV is not a substitute for those observations.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

ELIGIBLE_CLASSES = {"Small Cap", "Mid Cap"}
ELIGIBLE_SERIES = {"EQ"}
TIER_RULES = {
    "Tier 1 · Exceptional": {"score": 70.0, "evidence": 4, "turnover_cr": 5.0},
    "Tier 2 · Speculative": {"score": 45.0, "evidence": 2, "turnover_cr": 0.25},
}
OBSERVATION_MAX_AGE_MINUTES = 15
LIMITS = {
    "max_spread_pct": 0.50,
    "min_depth_coverage_multiple": 5.0,
    "max_market_impact_pct": 0.25,
    "min_price_band_headroom_pct": 2.0,
    "max_gap_pct": 3.0,
}


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def tier_qualification(candidate: dict) -> tuple[str, list[str]]:
    score = _number(candidate.get("score"))
    evidence = _number(candidate.get("evidenceComponents"))
    turnover = _number(candidate.get("medianTurnover"))
    if str(candidate.get("series") or "").strip().upper() != "EQ":
        return "Tier 3 · Radar only", ["Only main-board EQ series can qualify for a paper-trade tier; BZ and other series remain Radar-only."]
    for tier, rule in TIER_RULES.items():
        if (score is not None and score >= rule["score"]
                and evidence is not None and evidence >= rule["evidence"]
                and turnover is not None and turnover >= rule["turnover_cr"]):
            return tier, []
    return "Tier 3 · Radar only", [
        "Does not meet the initial transparent Tier 1/Tier 2 score, evidence and 20-session median-turnover heuristic."
    ]


def evaluate_candidate(candidate: dict, observation: dict | None,
                       now: datetime | None = None) -> dict:
    """Return a separate execution assessment; never mutate the discovery row."""
    tier, tier_flags = tier_qualification(candidate)
    symbol = str(candidate.get("symbol") or "").strip().upper()
    series = str(candidate.get("series") or "").strip().upper()
    category = str(candidate.get("marketCapClass") or "").strip()
    flags = list(tier_flags)
    checks: list[dict] = []
    def check(name: str, passed: bool | None, detail: str):
        # Callers distinguish missing evidence (None) from a verified failure
        # (False). Never globally downgrade deterministic failures to unknown.
        checks.append({"name": name, "status": "pass" if passed is True else "fail" if passed is False else "unverified", "detail": detail})
        if passed is not True:
            flags.append(detail)

    isin = str(candidate.get("isin") or "").strip().upper()
    identity_flag = candidate.get("identityVerified")
    if identity_flag is True:
        identity_ok = bool(symbol and series and re.fullmatch(r"INE[A-Z0-9]{9}", isin))
    elif identity_flag is False:
        identity_ok = False
    else:
        identity_ok = None
    check("NSE instrument identity", identity_ok,
          "Symbol/series/ISIN does not match the verified NSE security-master row." if identity_ok is False
          else "Exact NSE symbol/series/ISIN match verified against the current security-master-derived Radar universe." if identity_ok is True
          else "Exact NSE symbol/series/ISIN verification is unavailable.")
    category_ok = True if category in ELIGIBLE_CLASSES else False if category else None
    check("AMFI category", category_ok,
          "AMFI Small/Mid-cap category is not verified as eligible." if category_ok is not True else "AMFI category eligible.")
    asset_class = str(candidate.get("assetClass") or "").strip()
    if not series or not asset_class:
        equity_ok = None
    else:
        equity_ok = series in ELIGIBLE_SERIES and asset_class == "Equity"
    check("Main-board common equity", equity_ok,
          "Only main-board EQ common equity is paper-trade eligible; BZ and other series remain research-only." if equity_ok is not True else "Verified main-board EQ common equity.")
    check("Radar tier", tier in TIER_RULES,
          "Tier 3 is discovery-only." if tier not in TIER_RULES else "Tier 1/2 heuristic qualification.")

    if not isinstance(observation, dict):
        observation = {}
    source = str(observation.get("source") or "").strip()
    observed_at = _parse_timestamp(observation.get("asOf"))
    reference_now = now or datetime.now(timezone.utc)
    if reference_now.tzinfo is None:
        raise ValueError("now must be timezone-aware; refusing ambiguous freshness validation")
    now_utc = reference_now.astimezone(timezone.utc)
    age_minutes = (now_utc - observed_at).total_seconds() / 60 if observed_at else None
    auth_flag = observation.get("sourceAuthorised")
    licence_ref = str(observation.get("sourceLicenseReference") or "").strip()
    if auth_flag is False:
        source_authorised: bool | None = False
    elif auth_flag is True and licence_ref:
        source_authorised = True
    else:
        source_authorised = None
    if not source or observed_at is None or source_authorised is None:
        fresh: bool | None = None
    elif source_authorised is False:
        fresh = False
    else:
        fresh = bool(age_minutes is not None and 0 <= age_minutes <= OBSERVATION_MAX_AGE_MINUTES)
    check("Timestamped licensed observations", fresh,
          "Source timestamp is stale, future-dated or not valid for the declared source." if fresh is False
          else "Fresh timestamped source observation." if fresh is True
          else "A named source, timestamp and verified source authorisation are required.")
    check("Source authorisation", source_authorised,
          "Source use is not authorised for this private research purpose." if source_authorised is False
          else "Authorised private-use source attestation and permission reference verified." if source_authorised is True
          else "Private-use source attestation and licence/permission reference are missing.")
    order_basis = str(observation.get("referenceOrderSize") or "").strip()
    check("Reference order-size basis", True if order_basis else None,
          "Depth and impact observations lack a declared reference paper-order size.")
    instrument_verified = observation.get("instrumentVerified")
    halted = observation.get("halted")
    restricted = observation.get("restricted")
    if instrument_verified is False or halted is True or restricted is True:
        instrument_status: bool | None = False
    elif instrument_verified is True and halted is False and restricted is False:
        instrument_status = True
    else:
        instrument_status = None
    check("Instrument status", instrument_status,
          "Instrument identity, halt and restriction status are not all verified clear.")
    quote_usable = observation.get("quoteUsable")
    check("Quote integrity", quote_usable if isinstance(quote_usable, bool) else None,
          "Quote snapshot or last-trade timestamp is missing/stale, or the two-sided book is unavailable.")

    spread = _number(observation.get("spreadPct"))
    depth = _number(observation.get("depthCoverageMultiple"))
    impact = _number(observation.get("marketImpactPct"))
    headroom = _number(observation.get("priceBandHeadroomPct"))
    gap = _number(observation.get("openingGapPct"))
    check("Bid/ask spread", None if spread is None else 0 <= spread <= LIMITS["max_spread_pct"],
          "Spread unavailable or exceeds 0.50%.")
    check("Order-book depth", None if depth is None else depth >= LIMITS["min_depth_coverage_multiple"],
          "Verified depth coverage unavailable or below 5× the declared reference paper order.")
    check("Market impact", None if impact is None else 0 <= impact <= LIMITS["max_market_impact_pct"],
          "Reference-size market-impact estimate unavailable or exceeds 0.25%.")
    check("Price-band headroom", None if headroom is None else headroom >= LIMITS["min_price_band_headroom_pct"],
          "Official price-band headroom unavailable or below 2%.")
    check("Opening gap", None if gap is None else abs(gap) <= LIMITS["max_gap_pct"],
          "Opening gap unavailable or exceeds ±3%; no gap confirmation may be inferred pre-open.")
    circuit_locked = observation.get("circuitLocked")
    surveillance_clear = observation.get("surveillanceClear")
    if circuit_locked is True or surveillance_clear is False:
        circuit_status = False
    elif circuit_locked is False and surveillance_clear is True:
        circuit_status = True
    else:
        circuit_status = None
    check("Circuit and surveillance", circuit_status,
          "Official circuit-lock and surveillance clearance are not both verified.")
    corporate_action_clear = observation.get("corporateActionClear")
    check("Corporate actions", corporate_action_clear if isinstance(corporate_action_clear, bool) else None,
          "Corporate-action and event-risk checks are not confirmed clear.")
    stop_distance = _number(observation.get("stopDistancePct"))
    vol20 = _number(observation.get("volatility20Pct"))
    if stop_distance is None or vol20 is None or headroom is None:
        stop_ok = None
    else:
        stop_ok = stop_distance > 0 and stop_distance >= 1.5 * vol20 and stop_distance < headroom
    check("Stop-loss feasibility", stop_ok,
          "A volatility-aware stop cannot be verified inside available price-band headroom.")

    eligible = tier in TIER_RULES and all(item["status"] == "pass" for item in checks)
    if eligible:
        status = "conditional_paper_candidate"
        flags = []
    else:
        status = "research_only" if series == "EQ" and category in ELIGIBLE_CLASSES else "untradeable"
    return {
        "symbol": symbol,
        "series": series,
        "isin": isin,
        "marketCapClass": category,
        "score": _number(candidate.get("score")),
        "medianTurnover": _number(candidate.get("medianTurnover")),
        "ret1": _number(candidate.get("ret1")),
        "ret5": _number(candidate.get("ret5")),
        "relVol": _number(candidate.get("relVol")),
        "candidateTier": tier,
        "paperTradeEligible": bool(eligible),
        "tradeabilityStatus": status,
        "checks": checks,
        "riskFlags": list(dict.fromkeys(flags)),
        "observationSource": source or None,
        "observationAsOf": observation.get("asOf"),
        "observationAgeMinutes": round(age_minutes, 2) if age_minutes is not None else None,
        "limits": dict(LIMITS),
        "requiredControls": [
            "Reconfirm the official price band and surveillance status immediately before paper entry.",
            "Use a fresh timestamped bid/ask and depth snapshot; daily OHLCV is not order flow.",
            "Recompute gap, market impact and volatility-aware stop against the declared reference order size.",
            "Tier 2 requires reduced relative paper sizing; no fixed rupee allocation is assumed."
        ],
    }


def evaluate_universe(candidates: list[dict], observations: dict | None = None,
                      now: datetime | None = None) -> dict:
    observations = observations or {}
    results = [evaluate_candidate(row, observations.get(
        f'{row.get("symbol")}:{row.get("series")}', observations.get(str(row.get("symbol")))
    ), now=now) for row in candidates]
    return {
        "status": "available" if results else "empty",
        "asOf": (now or datetime.now(timezone.utc)).isoformat(),
        "mode": "fail_closed",
        "candidateCount": len(results),
        "conditionalPaperEligible": sum(row["paperTradeEligible"] for row in results),
        "researchOnly": sum(row["tradeabilityStatus"] == "research_only" for row in results),
        "untradeable": sum(row["tradeabilityStatus"] == "untradeable" for row in results),
        "dataLimitations": [
            "No spread, depth, market-impact, official circuit/surveillance or opening-gap values are inferred from daily OHLCV.",
            "Observations must be supplied in data/tradeability/observations.json by an authorised source and be no older than 15 minutes.",
            "Reference order-size depth and market-impact fields must describe the same declared paper-order sizing basis."
        ],
        "candidates": results,
    }
