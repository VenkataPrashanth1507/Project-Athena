"""Point-in-time fundamental acceleration + price-confirmation research filter.

This module creates cross-sectional ranks, not probabilities or return forecasts.
It is designed for multi-week swing research and must remain separate from Athena's
intraday Upstox model until the independent validation gates are met.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

FUNDAMENTAL_FIELDS = (
    "revenue_growth_yoy_pct",
    "pbt_pre_exceptional_growth_yoy_pct",
    "pat_growth_yoy_pct",
    "ebitda_margin_change_pp",
)
CURRENT_PRICE_FIELDS = ("momentum_20d_pct", "momentum_60d_pct")
EVENT_PRICE_FIELDS = ("event_momentum_20d_pct", "event_momentum_60d_pct")


def _finite_number(row: dict[str, Any], field: str) -> float:
    value = row.get(field)
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Missing numeric field: {field}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"Non-finite numeric field: {field}")
    return number


def _percentile_ranks(values: list[float]) -> list[float]:
    """Average-tie percentile ranks in (0, 1], deterministic for small universes."""
    ordered = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and ordered[j + 1][1] == ordered[i][1]:
            j += 1
        average_rank = ((i + 1) + (j + 1)) / 2.0
        percentile = average_rank / len(values)
        for position in range(i, j + 1):
            original_index = ordered[position][0]
            ranks[original_index] = percentile
        i = j + 1
    return ranks


def _passes_fundamental_gates(row: dict[str, Any], momentum_60d_field: str) -> bool:
    return (
        _finite_number(row, "revenue_growth_yoy_pct") > 0
        and _finite_number(row, "pbt_pre_exceptional_growth_yoy_pct") > 0
        and _finite_number(row, "pat_growth_yoy_pct") > 0
        and _finite_number(row, "ebitda_margin_change_pp") >= 0
        and _finite_number(row, momentum_60d_field) > 0
    )


def score_universe(rows: Iterable[dict[str, Any]], top_k: int = 5) -> dict[str, Any]:
    """Score an issuer universe using fundamentals (80%) + 20-session momentum (20%).

    Current eligibility requires positive YoY revenue, pre-exceptional PBT and PAT
    growth, non-negative derived EBITDA-margin change, and positive 60-session
    price momentum. If event-time momentum fields are supplied, the same gates
    are applied point-in-time to the historical event study.

    Forward-return fields, if present, are deliberately ignored by this function.
    """
    source = [dict(row) for row in rows]
    if not source:
        return {
            "status": "empty_universe",
            "score_is_probability": False,
            "candidates": [],
            "historical_candidates": [],
        }
    if top_k < 1:
        raise ValueError("top_k must be positive")

    required = FUNDAMENTAL_FIELDS + CURRENT_PRICE_FIELDS
    for row in source:
        for field in required:
            _finite_number(row, field)
        if not str(row.get("isin", "")).strip() or not str(row.get("symbol", "")).strip():
            raise ValueError("Each row requires a symbol and ISIN")

    factor_ranks: dict[str, list[float]] = {
        field: _percentile_ranks([_finite_number(row, field) for row in source])
        for field in FUNDAMENTAL_FIELDS
    }
    momentum_ranks = _percentile_ranks([
        _finite_number(row, "momentum_20d_pct") for row in source
    ])

    has_event_fields = all(
        all(field in row and row[field] is not None for field in EVENT_PRICE_FIELDS)
        for row in source
    )
    event_momentum_ranks = (
        _percentile_ranks([_finite_number(row, "event_momentum_20d_pct") for row in source])
        if has_event_fields else []
    )

    scored = []
    for index, row in enumerate(source):
        fundamental_score = sum(factor_ranks[field][index] for field in FUNDAMENTAL_FIELDS) / len(FUNDAMENTAL_FIELDS)
        current_score = 0.8 * fundamental_score + 0.2 * momentum_ranks[index]
        current_eligible = _passes_fundamental_gates(row, "momentum_60d_pct")
        item = {
            **row,
            "fundamental_score": round(fundamental_score, 6),
            "current_rank_score": round(current_score, 6),
            "current_eligible": current_eligible,
            "score_is_probability": False,
            "predicted_return_allowed": False,
        }
        if has_event_fields:
            event_score = 0.8 * fundamental_score + 0.2 * event_momentum_ranks[index]
            item["event_rank_score"] = round(event_score, 6)
            item["historical_eligible"] = _passes_fundamental_gates(row, "event_momentum_60d_pct")
        scored.append(item)

    current_candidates = sorted(
        (row for row in scored if row["current_eligible"]),
        key=lambda row: (-row["current_rank_score"], row["symbol"]),
    )[:top_k]
    historical_candidates = sorted(
        (row for row in scored if row.get("historical_eligible") is True),
        key=lambda row: (-row["event_rank_score"], row["symbol"]),
    )[:top_k]

    return {
        "status": "scored",
        "score_method": "0.8 * mean(fundamental percentile ranks) + 0.2 * 20-session momentum percentile rank",
        "eligibility_gates": [
            "YoY revenue growth > 0",
            "YoY pre-exceptional PBT growth > 0",
            "YoY PAT growth > 0",
            "Derived EBITDA-margin change >= 0 percentage points",
            "60-session price momentum > 0",
        ],
        "score_is_probability": False,
        "predicted_return_allowed": False,
        "universe_count": len(scored),
        "current_eligible_count": sum(row["current_eligible"] for row in scored),
        "historical_eligible_count": sum(row.get("historical_eligible") is True for row in scored),
        "rows": sorted(scored, key=lambda row: (-row["current_rank_score"], row["symbol"])),
        "candidates": current_candidates,
        "historical_candidates": historical_candidates,
    }
