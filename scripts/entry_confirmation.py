"""Fail-closed daily entry confirmation annotations for Athena research candidates.

This module does not predict returns or approve trades. It penalizes late/extended
setups in the research ordering and explicitly blocks entry confirmation when
required daily context or live confirmation is absent.
"""
from __future__ import annotations

from math import isfinite
from typing import Any

ENTRY_REQUIRED_FEATURES = (
    "RET1",
    "RET5",
    "RET20",
    "REL_VOL20",
    "REL_TURN20",
    "BREAK20",
    "CLOSE_LOCATION",
    "VOL_NORM_MOM",
)


def _number(features: dict[str, Any], key: str) -> float | None:
    value = features.get(key)
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if isfinite(parsed) else None


def assess_entry_confirmation(
    features: dict[str, Any] | None,
    *,
    consensus_score: float | None = None,
) -> dict[str, Any]:
    """Annotate extension risk and missing context without removing discoveries."""
    values = features if isinstance(features, dict) else {}
    observed = {key: _number(values, key) for key in ENTRY_REQUIRED_FEATURES}
    missing = [key for key, value in observed.items() if value is None]
    ret1 = observed["RET1"]
    ret5 = observed["RET5"]
    ret20 = observed["RET20"]
    rel_vol = observed["REL_VOL20"]
    close_location = observed["CLOSE_LOCATION"]

    risk_flags: list[str] = []
    penalty = 0

    if ret1 is not None:
        if ret1 >= 0.15:
            penalty += 25
            risk_flags.append("Prior-session surge >=15%: high late-entry and exhaustion risk.")
        elif ret1 >= 0.10:
            penalty += 18
            risk_flags.append("Prior-session surge >=10%: require a fresh base or orderly retest.")
        elif ret1 >= 0.08:
            penalty += 12
            risk_flags.append("Prior-session surge >=8%: do not chase without fresh entry structure.")

    if ret5 is not None:
        if ret5 >= 0.40:
            penalty += 15
            risk_flags.append("Five-session advance >=40%: materially extended.")
        elif ret5 >= 0.25:
            penalty += 10
            risk_flags.append("Five-session advance >=25%: extended; require consolidation.")
        elif ret5 >= 0.20:
            penalty += 6
            risk_flags.append("Five-session advance >=20%: continuation needs confirmation.")

    if ret20 is not None and ret20 >= 0.40:
        penalty += 7
        risk_flags.append("Twenty-session advance >=40%: check distance from trend support.")
    elif ret20 is not None and ret20 >= 0.30:
        penalty += 4
        risk_flags.append("Twenty-session advance >=30%: trend may be extended.")

    # Exceptional volume is not automatically bearish. When it coincides with
    # a large price move, require independently verified catalyst/event context.
    if rel_vol is not None and ret1 is not None:
        if rel_vol >= 50 and ret1 >= 0.05:
            penalty += 12
            risk_flags.append("Relative volume >=50x with a >=5% prior-session move: verify catalyst, corporate action and source data before entry.")
        elif rel_vol >= 20 and ret1 >= 0.08:
            penalty += 8
            risk_flags.append("Relative volume >=20x with an >=8% prior-session move: event-volume anomaly requires review.")

    if close_location is not None and close_location <= 0.25:
        penalty += 6
        risk_flags.append("Close in the bottom quarter of the daily range: weak close-location confirmation.")

    if missing:
        penalty += min(15, 3 * len(missing))
        risk_flags.append("Entry context incomplete: " + ", ".join(missing) + ".")

    penalty = min(50, penalty)
    adjusted_score = None
    if consensus_score is not None:
        try:
            score = float(consensus_score)
            if isfinite(score):
                adjusted_score = round(max(0.0, score - penalty), 4)
        except (TypeError, ValueError, OverflowError):
            adjusted_score = None

    if any(flag for flag in risk_flags if not flag.startswith("Entry context incomplete")):
        status = "blocked_risk_review"
    elif missing:
        status = "blocked_incomplete_features"
    else:
        # Daily features alone never confirm an intraday entry or execution.
        status = "awaiting_intraday_confirmation"

    entry_reasons = list(risk_flags)
    if missing:
        entry_reasons.append("Live entry confirmation, spread/depth checks and stop feasibility remain separate mandatory gates.")

    return {
        "featureCompleteness": {
            "available": len(ENTRY_REQUIRED_FEATURES) - len(missing),
            "required": len(ENTRY_REQUIRED_FEATURES),
            "missing": missing,
        },
        "entryStatus": status,
        "entryConfirmed": False,
        "entryReasons": entry_reasons,
        "riskFlags": risk_flags,
        "riskPenaltyPoints": penalty,
        "riskAdjustedResearchScore": adjusted_score,
        "paperTradeEligible": False,
    }
