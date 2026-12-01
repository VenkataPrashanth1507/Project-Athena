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
        # No observation payload means these controls are unknown, not proven
        # violations. They still fail closed for eligibility, but are reported
        # accurately as unverified rather than failed.
        if not has_observation and passed is False:
            passed = None
        checks.append({"name": name, "status": "pass" if passed is True else "fail" if passed is False else "unverified", "detail": detail})
        if passed is not True:
            flags.append(detail)

    isin = str(candidate.get("isin") or "").strip().upper()
    check("NSE instrument identity", bool(symbol and series and re.fullmatch(r"INE[A-Z0-9]{9}", isin)),
          "NSE symbol/series/ISIN mapping is missing or invalid.")
    check("AMFI category", category in ELIGIBLE_CLASSES,
          "AMFI Small/Mid-cap category is not verified as eligible." if category not in ELIGIBLE_CLASSES else "AMFI category eligible.")
    check("Main-board common equity", series in ELIGIBLE_SERIES,
          "Only main-board EQ common equity is paper-trade eligible; BZ and other series remain research-only." if series not in ELIGIBLE_SERIES else "EQ series.")
    check("Radar tier", tier in TIER_RULES,
          "Tier 3 is discovery-only." if tier not in TIER_RULES else "Tier 1/2 heuristic qualification.")

    has_observation = isinstance(observation, dict) and bool(observation)
    if not isinstance(observation, dict):
        observation = {}
    source = str(observation.get("source") or "").strip()
    observed_at = _parse_timestamp(observation.get("asOf"))
    reference_now = now or datetime.now(timezone.utc)
    if reference_now.tzinfo is None:
        raise ValueError("now must be timezone-aware; refusing ambiguous freshness validation")
    now_utc = reference_now.astimezone(timezone.utc)
    age_minutes = (now_utc - observed_at).total_seconds() / 60 if observed_at else None
    source_authorised = observation.get("sourceAuthorised") is True and bool(str(observation.get("sourceLicenseReference") or "").strip())
    fresh = bool(source and source_authorised and observed_at and 0 <= age_minutes <= OBSERVATION_MAX_AGE_MINUTES)
    check("Timestamped licensed observations", fresh,
          "No fresh (≤15-minute), timestamped execution observation from a named source." if not fresh else "Fresh source observation.")
    check("Source authorisation", source_authorised,
          "Authorised source attestation and licence/permission reference are missing.")
    check("Reference order-size basis", bool(str(observation.get("referenceOrderSize") or "").strip()),
          "Depth and impact observations lack a declared reference paper-order size.")
    check("Instrument status", observation.get("instrumentVerified") is True
          and observation.get("halted") is False and observation.get("restricted") is False,
          "Instrument identity, halt and restriction status are not all verified clear.")

    spread = _number(observation.get("spreadPct"))
    depth = _number(observation.get("depthCoverageMultiple"))
    impact = _number(observation.get("marketImpactPct"))
    headroom = _number(observation.get("priceBandHeadroomPct"))
    gap = _number(observation.get("openingGapPct"))
    check("Bid/ask spread", spread is not None and 0 <= spread <= LIMITS["max_spread_pct"],
          "Spread unavailable or exceeds 0.50%.")
    check("Order-book depth", depth is not None and depth >= LIMITS["min_depth_coverage_multiple"],
          "Verified depth coverage unavailable or below 5× the declared reference paper order.")
    check("Market impact", impact is not None and 0 <= impact <= LIMITS["max_market_impact_pct"],
          "Reference-size market-impact estimate unavailable or exceeds 0.25%.")
    check("Price-band headroom", headroom is not None and headroom >= LIMITS["min_price_band_headroom_pct"],
          "Official price-band headroom unavailable or below 2%.")
    check("Opening gap", gap is not None and abs(gap) <= LIMITS["max_gap_pct"],
          "Opening gap unavailable or exceeds ±3%; no gap confirmation may be inferred pre-open.")
    check("Circuit and surveillance", observation.get("circuitLocked") is False
          and observation.get("surveillanceClear") is True,
          "Official circuit-lock and surveillance clearance are not both verified.")
    check("Corporate actions", observation.get("corporateActionClear") is True,
          "Corporate-action and event-risk checks are not confirmed clear.")
    stop_distance = _number(observation.get("stopDistancePct"))
    vol20 = _number(observation.get("volatility20Pct"))
    stop_ok = (stop_distance is not None and vol20 is not None
               and stop_distance > 0 and stop_distance >= 1.5 * vol20
               and (headroom is not None and stop_distance < headroom))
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
