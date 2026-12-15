"""Athena 3.0 prediction-first shadow ranking and evaluation primitives.

This module deliberately does not emit probabilities or predicted returns.
It ranks candidates using point-in-time features, then evaluates rankings only
when a historical point-in-time eligible-universe flag is explicitly supplied.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FEATURES = {
    "acceleration": ("ACCELERATION", 0.20),
    "relative_volume": ("REL_VOL20", 0.18),
    "relative_turnover": ("REL_TURN20", 0.18),
    "momentum_5d": ("RET5", 0.12),
    "momentum_20d": ("RET20", 0.06),
    "breakout": ("BREAK20", 0.12),
    "close_location": ("CLOSE_LOCATION", 0.08),
    "volatility_scaled_momentum": ("VOL_NORM_MOM", 0.06),
}

MIN_V3_FEATURE_COVERAGE = 0.75
MIN_PRECISION_FEATURE_COVERAGE = 0.75

BASELINES = {
    "dashboard_weighted_radar_score": "RADAR_SCORE",
    "previous_session_momentum": "RET1",
    "three_session_momentum": "RET3",
    "five_session_momentum": "RET5",
    "turnover_surprise": "REL_TURN20",
    "volume_surprise": "REL_VOL20",
    "breakout_only": "BREAK20",
}


def _num(frame: pd.DataFrame, col: str) -> pd.Series:
    if col not in frame:
        return pd.Series(np.nan, index=frame.index, dtype="float64")
    return pd.to_numeric(frame[col], errors="coerce").replace([np.inf, -np.inf], np.nan)


def add_prediction_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Add cross-sectional V3 features using data available at each row's date."""
    required = {"DATE", "SYMBOL", "SERIES", "RET1", "RET5", "RET20",
                "REL_VOL20", "REL_TURN20", "BREAK20"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError("Missing V3 feature inputs: " + ", ".join(sorted(missing)))
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    if out["DATE"].isna().any():
        raise ValueError("DATE contains invalid values")
    if out.duplicated(["DATE", "SYMBOL", "SERIES"]).any():
        raise ValueError("Duplicate DATE/SYMBOL/SERIES rows")
    ret1, ret5 = _num(out, "RET1"), _num(out, "RET5")
    out["ACCELERATION"] = ret1 - ret5 / 5.0
    high, low, close = _num(out, "HIGH_PRICE"), _num(out, "LOW_PRICE"), _num(out, "CLOSE_PRICE")
    span = (high - low).where((high - low) > 0)
    out["CLOSE_LOCATION"] = ((close - low) / span).clip(0, 1) if {"HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE"}.issubset(out.columns) else np.nan
    # RET20 is a completed-session feature. Volatility is supplied by the
    # upstream feature builder when available; absent volatility stays missing.
    vol = _num(out, "VOLATILITY20")
    out["VOL_NORM_MOM"] = _num(out, "RET5").div(vol.where(vol > 0))
    return out


def _rank_pct(values: pd.Series) -> pd.Series:
    values = _num(pd.DataFrame({"x": values}), "x")
    return values.rank(method="average", pct=True)


def rank_v3(cross_section: pd.DataFrame) -> pd.DataFrame:
    """Rank one forecast-date cross-section after a minimum feature-coverage gate.

    Low-coverage securities remain in the returned audit frame, but do not
    receive a score or rank and do not affect the percentile distributions of
    admitted securities. A sparse row must never become a top-ranked name by
    renormalising one or two attractive features.
    """
    if cross_section.empty:
        return cross_section.assign(
            V3_FEATURE_COVERAGE=pd.Series(dtype="float64"),
            V3_COVERAGE_GATE_PASSED=pd.Series(dtype="bool"),
            V3_SCORE=pd.Series(dtype="float64"),
            V3_RANK=pd.Series(dtype="Int64"),
        )
    if cross_section["DATE"].nunique() != 1:
        raise ValueError("rank_v3 accepts exactly one forecast date")
    data = cross_section.copy()
    feature_names = [column for column, _ in FEATURES.values()]
    values = pd.DataFrame(
        {column: _num(data, column) for column in feature_names},
        index=data.index,
    )
    coverage = values.notna().sum(axis=1) / float(len(feature_names))
    admitted = coverage >= MIN_V3_FEATURE_COVERAGE

    total = pd.Series(0.0, index=data.index)
    weight = pd.Series(0.0, index=data.index)
    for column, feature_weight in FEATURES.values():
        # Percentile distributions are calculated only among rows that pass
        # the same coverage gate. Missingness cannot change another stock's
        # percentile merely by entering the cross-section with one feature.
        eligible_values = values[column].where(admitted)
        ranked = eligible_values.rank(method="average", pct=True)
        valid = admitted & eligible_values.notna()
        total.loc[valid] += ranked.loc[valid] * feature_weight
        weight.loc[valid] += feature_weight

    data["V3_FEATURE_COVERAGE"] = coverage.clip(0.0, 1.0)
    data["V3_COVERAGE_GATE_PASSED"] = admitted.astype(bool)
    data["V3_MISSING_FEATURES"] = data.apply(
        lambda row: [
            column for column in feature_names
            if column not in data.columns or pd.isna(row.get(column))
        ],
        axis=1,
    )
    data["V3_SCORE"] = ((total / weight.replace(0, np.nan)) * 100.0).where(admitted)
    data["V3_RANK"] = data["V3_SCORE"].rank(
        method="first", ascending=False
    ).astype("Int64")
    return data.sort_values(["V3_RANK", "SYMBOL"], na_position="last")


def rank_precision_first(cross_section: pd.DataFrame, min_families: int = 2) -> pd.DataFrame:
    """Precision-oriented rank with independent-family and coverage gates.

    The minimum coverage is evaluated across the complete eight-feature entry
    set. Only admitted rows participate in within-feature percentile ranks.
    Family count alone is insufficient: two correlated values in an otherwise
    mostly missing row must not masquerade as a complete evidence snapshot.
    """
    if min_families < 1 or min_families > 3:
        raise ValueError("min_families must be between 1 and 3")
    if cross_section.empty:
        return cross_section.assign(
            PRECISION_SCORE=pd.Series(dtype="float64"),
            PRECISION_RANK=pd.Series(dtype="Int64"),
            PRECISION_EVIDENCE_FAMILIES=pd.Series(dtype="int64"),
            PRECISION_FEATURE_COVERAGE=pd.Series(dtype="float64"),
            PRECISION_COVERAGE_GATE_PASSED=pd.Series(dtype="bool"),
        )
    if "DATE" not in cross_section or cross_section["DATE"].nunique() != 1:
        raise ValueError("rank_precision_first accepts exactly one cross-section")

    data = cross_section.copy()
    entry_features = [
        "RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20",
        "BREAK20", "CLOSE_LOCATION", "VOL_NORM_MOM",
    ]
    values = pd.DataFrame(
        {column: _num(data, column) for column in entry_features},
        index=data.index,
    )
    coverage = values.notna().sum(axis=1) / float(len(entry_features))
    admitted = coverage >= MIN_PRECISION_FEATURE_COVERAGE

    family_inputs = {
        "momentum": ["RET1", "RET5", "RET20"],
        "participation": ["REL_VOL20", "REL_TURN20"],
        "structure": ["BREAK20", "CLOSE_LOCATION"],
    }
    family_weights = {"momentum": 0.40, "participation": 0.40, "structure": 0.20}
    family_scores = {}
    family_presence = {}
    for family, columns in family_inputs.items():
        raw_family_values = pd.concat([values[column] for column in columns], axis=1)
        family_presence[family] = raw_family_values.notna().any(axis=1)

        ranked_columns = [
            values[column].where(admitted).rank(method="average", pct=True)
            for column in columns
        ]
        ranked = pd.concat(ranked_columns, axis=1)
        family_scores[family] = ranked.mean(axis=1, skipna=True).where(
            admitted & ranked.notna().any(axis=1)
        )

    family_frame = pd.DataFrame(family_scores, index=data.index)
    # Preserve the raw evidence-family count for diagnostics even when a row
    # fails the overall coverage gate and is therefore not eligible to rank.
    evidence_count = pd.DataFrame(family_presence, index=data.index).sum(axis=1)
    weighted_total = pd.Series(0.0, index=data.index)
    available_weight = pd.Series(0.0, index=data.index)
    for family, family_weight in family_weights.items():
        valid = family_frame[family].notna()
        weighted_total.loc[valid] += family_frame.loc[valid, family] * family_weight
        available_weight.loc[valid] += family_weight

    data["PRECISION_EVIDENCE_FAMILIES"] = evidence_count.astype(int)
    data["PRECISION_FEATURE_COVERAGE"] = coverage.clip(0.0, 1.0)
    data["PRECISION_COVERAGE_GATE_PASSED"] = admitted.astype(bool)
    data["PRECISION_MISSING_FEATURES"] = data.apply(
        lambda row: [
            column for column in entry_features
            if column not in data.columns or pd.isna(row.get(column))
        ],
        axis=1,
    )
    valid_score = admitted & evidence_count.ge(min_families)
    data["PRECISION_SCORE"] = (
        weighted_total / available_weight.replace(0, np.nan)
    ).where(valid_score) * 100.0
    data["PRECISION_RANK"] = data["PRECISION_SCORE"].rank(
        method="first", ascending=False
    ).astype("Int64")
    return data.sort_values(["PRECISION_RANK", "SYMBOL"], na_position="last")





def rank_liquidity_aware(
    cross_section: pd.DataFrame,
    *,
    min_turnover_cr: float = 0.25,
    min_feature_coverage: float = 0.80,
) -> pd.DataFrame:
    """Rank a Small/Mid EQ cross-section with an explicit absolute-liquidity gate.

    This is a research-ranking challenger, not a fitted model. It groups
    correlated inputs into five evidence families and caps extreme relative
    activity before percentile ranking. Thin names remain in the audit output
    with no LAF score/rank rather than being silently deleted.
    """
    if min_turnover_cr < 0 or not 0 < min_feature_coverage <= 1:
        raise ValueError("Invalid liquidity-aware ranking thresholds")
    if cross_section.empty:
        return cross_section.assign(
            MEDIAN_TURNOVER_CR=pd.Series(dtype="float64"),
            LAF_FEATURE_COVERAGE=pd.Series(dtype="float64"),
            LAF_COVERAGE_GATE_PASSED=pd.Series(dtype="bool"),
            LAF_LIQUIDITY_GATE_PASSED=pd.Series(dtype="bool"),
            LAF_EVIDENCE_FAMILIES=pd.Series(dtype="int64"),
            LAF_SCORE=pd.Series(dtype="float64"),
            LAF_RANK=pd.Series(dtype="Int64"),
            LAF_MISSING_FEATURES=pd.Series(dtype="object"),
        )
    if "DATE" not in cross_section or cross_section["DATE"].nunique() != 1:
        raise ValueError("rank_liquidity_aware accepts exactly one cross-section")
    required_identity = {"SYMBOL", "SERIES", "MARKET_CAP_CLASS", "ASSET_CLASS"}
    missing_identity = required_identity - set(cross_section.columns)
    if missing_identity:
        raise ValueError("Missing liquidity-aware identity fields: " + ", ".join(sorted(missing_identity)))

    data = cross_section.copy()
    feature_names = [
        "RET1", "RET5", "RET20", "ACCELERATION", "REL_VOL20",
        "REL_TURN20", "BREAK20", "CLOSE_LOCATION", "VOL_NORM_MOM",
        "MEDIAN_TURNOVER_CR",
    ]
    values = pd.DataFrame(
        {column: _num(data, column) for column in feature_names},
        index=data.index,
    )
    coverage = values.notna().sum(axis=1) / float(len(feature_names))
    liquidity = values["MEDIAN_TURNOVER_CR"]
    eligible_identity = (
        data["SERIES"].astype("string").str.strip().str.upper().eq("EQ")
        & data["ASSET_CLASS"].astype("string").str.strip().eq("Equity")
        & data["MARKET_CAP_CLASS"].astype("string").str.strip().isin(["Small Cap", "Mid Cap"])
    )
    coverage_gate = coverage >= min_feature_coverage
    liquidity_gate = liquidity.ge(min_turnover_cr)
    admitted = eligible_identity & coverage_gate & liquidity_gate

    # Convert long-tailed activity and turnover measures before ranking. A
    # single 100x anomaly must not drown out the rest of the cross-section.
    ranked_values = {
        "RET1": values["RET1"],
        "RET5": values["RET5"],
        "RET20": values["RET20"],
        "ACCELERATION": values["ACCELERATION"],
        "REL_VOL20": np.log1p(values["REL_VOL20"].clip(lower=0, upper=50)),
        "REL_TURN20": np.log1p(values["REL_TURN20"].clip(lower=0, upper=50)),
        "BREAK20": values["BREAK20"].clip(0, 1),
        "CLOSE_LOCATION": values["CLOSE_LOCATION"].clip(0, 1),
        "VOL_NORM_MOM": values["VOL_NORM_MOM"],
        "MEDIAN_TURNOVER_CR": np.log1p(liquidity.clip(lower=0)),
    }
    family_inputs = {
        "momentum": (("RET1", "RET5", "RET20", "ACCELERATION"), 0.25),
        "participation": (("REL_VOL20", "REL_TURN20"), 0.20),
        "structure": (("BREAK20", "CLOSE_LOCATION"), 0.15),
        "volatility_adjusted": (("VOL_NORM_MOM",), 0.15),
        "absolute_liquidity": (("MEDIAN_TURNOVER_CR",), 0.25),
    }
    family_scores: dict[str, pd.Series] = {}
    for family, (columns, _weight) in family_inputs.items():
        components = []
        for column in columns:
            series = ranked_values[column].where(admitted)
            components.append(series.rank(method="average", pct=True))
        family_frame = pd.concat(components, axis=1)
        family_scores[family] = family_frame.mean(axis=1, skipna=True).where(
            admitted & family_frame.notna().any(axis=1)
        )

    family_frame = pd.DataFrame(family_scores, index=data.index)
    evidence_count = family_frame.notna().sum(axis=1).astype(int)
    total = pd.Series(0.0, index=data.index)
    available_weight = pd.Series(0.0, index=data.index)
    for family, (_columns, weight) in family_inputs.items():
        valid = family_frame[family].notna()
        total.loc[valid] += family_frame.loc[valid, family] * weight
        available_weight.loc[valid] += weight

    eligible = admitted & evidence_count.ge(4)
    data["MEDIAN_TURNOVER_CR"] = liquidity
    data["LAF_FEATURE_COVERAGE"] = coverage.clip(0.0, 1.0)
    data["LAF_COVERAGE_GATE_PASSED"] = coverage_gate.astype(bool)
    data["LAF_LIQUIDITY_GATE_PASSED"] = (
        eligible_identity & liquidity_gate
    ).astype(bool)
    data["LAF_EVIDENCE_FAMILIES"] = evidence_count
    data["LAF_MISSING_FEATURES"] = data.apply(
        lambda row: [name for name in feature_names if pd.isna(row.get(name))],
        axis=1,
    )
    data["LAF_SCORE"] = (
        (total / available_weight.replace(0, np.nan)) * 100.0
    ).where(eligible)
    data["LAF_RANK"] = data["LAF_SCORE"].rank(
        method="first", ascending=False
    ).astype("Int64")
    data["LAF_MIN_TURNOVER_CR"] = float(min_turnover_cr)
    return data.sort_values(["LAF_RANK", "SYMBOL"], na_position="last")


def _dcg(relevance: np.ndarray) -> float:
    if len(relevance) == 0:
        return 0.0
    discounts = np.log2(np.arange(2, len(relevance) + 2))
    return float(np.sum((2.0 ** relevance - 1.0) / discounts))


def _ranking_metrics(group: pd.DataFrame, score_col: str, k: int) -> dict:
    data = group.dropna(subset=[score_col, "FWD1"]).copy()
    n = len(data)
    if n == 0:
        return {"n": 0}
    actual = data.nlargest(min(k, n), "FWD1").index
    selected = data.nlargest(min(k, n), score_col)
    actual_set = set(actual)
    selected_set = set(selected.index)
    precision = len(actual_set & selected_set) / max(1, len(selected_set))
    recall = len(actual_set & selected_set) / max(1, len(actual_set))
    ordered_relevance = data["FWD1"].rank(method="min", ascending=False).le(k).astype(int)
    rel = ordered_relevance.loc[selected.index].to_numpy(dtype=float)
    ideal = np.sort(ordered_relevance.to_numpy(dtype=float))[::-1][:len(rel)]
    ndcg = _dcg(rel) / _dcg(ideal) if _dcg(ideal) else 0.0
    selected_returns = selected["FWD1"]
    return {
        "n": int(n), "precision_at_k": float(precision), "recall_at_k": float(recall),
        "ndcg_at_k": float(ndcg), "selected_positive_pct": float((selected_returns > 0).mean() * 100),
        "selected_gt3_pct": float((selected_returns > .03).mean() * 100),
        "selected_gt5_pct": float((selected_returns > .05).mean() * 100),
        "selected_mean_return_pct": float(selected_returns.mean() * 100),
        "selected_median_return_pct": float(selected_returns.median() * 100),
    }


def evaluate_rankings(panel: pd.DataFrame, eligible_col: str = "PIT_ELIGIBLE",
                      min_universe: int = 25) -> dict:
    """Chronological descriptive ranking evaluation, gated on PIT membership.

    This evaluates frozen feature rankings against next-session outcomes. It is
    not a fitted ML walk-forward model and cannot establish calibrated odds.
    """
    required = {"DATE", "SYMBOL", "SERIES", "ISIN", "MARKET_CAP_CLASS", "ASSET_CLASS", "FWD1", eligible_col}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError("Missing evaluation inputs: " + ", ".join(sorted(missing)))
    eligible = panel.loc[
        panel[eligible_col].fillna(False).astype(bool)
        & panel["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap"])
        & panel["SERIES"].astype(str).str.upper().isin(["EQ", "BZ"])
        & panel["ASSET_CLASS"].eq("Equity")
        & panel["ISIN"].astype(str).str.fullmatch(r"INE[A-Z0-9]{9}", na=False)
    ].copy()
    eligible["DATE"] = pd.to_datetime(eligible["DATE"]).dt.normalize()
    if eligible.empty:
        return {"status": "blocked_no_point_in_time_universe", "dates_evaluated": 0, "methods": {}}
    eligible = add_prediction_features(eligible)
    methods = {name: [] for name in ["athena_3_score", "precision_first_consensus", *BASELINES]}
    evaluated_dates = []
    for date, daily in eligible.groupby("DATE", sort=True):
        if len(daily) < min_universe or daily["FWD1"].notna().sum() < min_universe:
            continue
        evaluated_dates.append(pd.Timestamp(date))
        ranked = rank_v3(daily)
        ranked = ranked.copy()
        precision_ranked = rank_precision_first(daily, min_families=2)
        # Keep every eligible security in the denominator. Candidates without
        # two evidence families are ranked last, not silently removed.
        precision_scores = precision_ranked.set_index(precision_ranked.index)["PRECISION_SCORE"]
        ranked["__PRECISION_SCORE"] = precision_scores.reindex(ranked.index).fillna(-1.0)
        for k in (10, 20):
            metrics = _ranking_metrics(ranked, "__PRECISION_SCORE", k)
            if metrics.get("n", 0):
                methods["precision_first_consensus"].append({"k": k, **metrics})
        ranked["__RET1_SCORE"] = _rank_pct(_num(ranked, "RET1"))
        for name, col in BASELINES.items():
            ranked["__BASELINE"] = _rank_pct(_num(ranked, col))
            if ranked["__BASELINE"].notna().any():
                for k in (10, 20):
                    metrics = _ranking_metrics(ranked, "__BASELINE", k)
                    if metrics.get("n", 0):
                        methods[name].append({"k": k, **metrics})
        for k in (10, 20):
            metrics = _ranking_metrics(ranked, "V3_SCORE", k)
            if metrics.get("n", 0):
                methods["athena_3_score"].append({"k": k, **metrics})
    summary = {}
    for name, rows in methods.items():
        summary[name] = {}
        for k in (10, 20):
            subset = [r for r in rows if r["k"] == k]
            fields = [f for f in subset[0] if f not in {"k", "n"}] if subset else []
            summary[name][str(k)] = {
                "sessions": len(subset),
                "mean_universe_n": float(np.mean([r["n"] for r in subset])) if subset else None,
                **{field: float(np.mean([r[field] for r in subset])) for field in fields},
            }
    dates = evaluated_dates
    return {
        "status": "evaluated" if dates else "no_evaluable_sessions",
        "dates_evaluated": len(dates),
        "first_date": pd.Timestamp(dates[0]).date().isoformat() if dates else None,
        "last_date": pd.Timestamp(dates[-1]).date().isoformat() if dates else None,
        "methods": summary,
        "interpretation": "Descriptive historical ranking comparison only; no fitted model, calibration or execution-cost adjustment.",
    }
