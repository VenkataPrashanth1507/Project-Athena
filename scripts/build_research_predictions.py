#!/usr/bin/env python3
"""Experimental, research-only next-session intraday model for Athena.

This model is deliberately separate from the production NSE/AMFI challenger.
It uses only features knowable after a completed NSE session and predicts the
following session's open-to-close return. It does not produce an entry price,
a broker execution signal, or a paper-trade admission.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, mean_absolute_error, roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
KEYS = ["SYMBOL", "SERIES"]
TARGET = "FWD1_OPEN_TO_CLOSE"
MIN_TURNOVER_CR = 0.25
MIN_FEATURE_COVERAGE = 0.75
MAX_ROWS_PER_SESSION = 350
VALIDATION_SESSIONS = 90
FOLD_COUNT = 3
FEATURES = [
    "DAILY_RET",
    "MOMENTUM_5",
    "MOMENTUM_20",
    "INTRADAY_RETURN",
    "INTRADAY_RANGE_PCT",
    "CLOSE_LOCATION",
    "GAP_PCT",
    "REL_TURN20_LOG",
    "TURNOVER_CR_LOG",
    "MEDIAN_TURNOVER_CR_LOG",
    "VOLATILITY20",
    "MARKET_MEDIAN_INTRADAY",
    "MARKET_BREADTH",
    "RELATIVE_INTRADAY_RETURN",
]


def _number(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return None if not np.isfinite(value) else float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def add_research_features(panel: pd.DataFrame) -> pd.DataFrame:
    """Create price/turnover features without AMFI membership or adjusted-close inputs."""
    required = {
        "DATE", "SYMBOL", "SERIES", "PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE",
        "LOW_PRICE", "CLOSE_PRICE", "TURNOVER_CR", "LIQUIDITY_MED20_CR",
        "REL_TURN20", "VOLATILITY20", "RET1", TARGET,
    }
    missing = sorted(required - set(panel.columns))
    if missing:
        raise ValueError("Research panel is missing required columns: " + ", ".join(missing))

    out = panel.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    if out["DATE"].isna().any():
        raise ValueError("Research panel contains invalid exchange dates")
    out["SYMBOL"] = out["SYMBOL"].astype("string").str.strip().str.upper()
    out["SERIES"] = out["SERIES"].astype("string").str.strip().str.upper()
    out = out.sort_values(KEYS + ["DATE"]).reset_index(drop=True)
    if out.duplicated(["DATE"] + KEYS).any():
        raise ValueError("Research panel contains duplicate DATE/SYMBOL/SERIES keys")

    for column in [
        "PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE",
        "TURNOVER_CR", "LIQUIDITY_MED20_CR", "REL_TURN20", "VOLATILITY20",
        "RET1", TARGET,
    ]:
        if column in out:
            out[column] = _number(out[column])

    open_price = out["OPEN_PRICE"].where(out["OPEN_PRICE"] > 0)
    prev_close = out["PREV_CLOSE"].where(out["PREV_CLOSE"] > 0)
    span = (out["HIGH_PRICE"] - out["LOW_PRICE"]).where(
        (out["HIGH_PRICE"] - out["LOW_PRICE"]) > 0
    )
    out["INTRADAY_RETURN"] = out["CLOSE_PRICE"].div(open_price).sub(1).clip(-0.50, 0.50)
    out["INTRADAY_RANGE_PCT"] = (
        (out["HIGH_PRICE"] - out["LOW_PRICE"]).div(open_price).clip(0, 0.50)
    )
    # Large ex-date gaps can be caused by splits/bonuses as well as market
    # repricing. Cap their feature influence; never claim this replaces a
    # complete corporate-action adjustment history.
    out["GAP_PCT"] = open_price.div(prev_close).sub(1).clip(-0.25, 0.25)
    out["CLOSE_LOCATION"] = (
        (out["CLOSE_PRICE"] - out["LOW_PRICE"]).div(span).clip(0, 1)
    )

    # Use exact common NSE session endpoints and do not compress a security's
    # missing sessions into shorter lookbacks. Returns are capped to limit the
    # impact of unadjusted corporate-action jumps in this experimental model.
    out["DAILY_RET"] = out["RET1"].clip(-0.25, 0.25)
    session_index = pd.DatetimeIndex(sorted(out["DATE"].unique()))
    out["MOMENTUM_5"] = np.nan
    out["MOMENTUM_20"] = np.nan
    out["MEDIAN_INTRADAY_RANGE_20"] = np.nan
    for row_indices in out.groupby(KEYS, sort=False, observed=True).groups.values():
        stock = out.loc[row_indices].set_index("DATE").sort_index()
        aligned_return = stock["DAILY_RET"].reindex(session_index)
        aligned_range = stock["INTRADAY_RANGE_PCT"].reindex(session_index)
        momentum_5 = aligned_return.rolling(5, min_periods=4).sum()
        momentum_20 = aligned_return.rolling(20, min_periods=16).sum()
        median_range_20 = aligned_range.rolling(20, min_periods=10).median()
        current_dates = out.loc[row_indices, "DATE"]
        out.loc[row_indices, "MOMENTUM_5"] = current_dates.map(momentum_5).to_numpy()
        out.loc[row_indices, "MOMENTUM_20"] = current_dates.map(momentum_20).to_numpy()
        out.loc[row_indices, "MEDIAN_INTRADAY_RANGE_20"] = current_dates.map(median_range_20).to_numpy()
    out["VOLATILITY20"] = out["VOLATILITY20"].clip(lower=0, upper=0.20)

    out["REL_TURN20_LOG"] = np.log1p(out["REL_TURN20"].clip(lower=0, upper=100))
    out["TURNOVER_CR_LOG"] = np.log1p(out["TURNOVER_CR"].clip(lower=0))
    out["MEDIAN_TURNOVER_CR_LOG"] = np.log1p(
        out["LIQUIDITY_MED20_CR"].clip(lower=0)
    )

    market_median = out.groupby("DATE", sort=False)["INTRADAY_RETURN"].transform("median")
    market_breadth = out.assign(
        _POSITIVE=out["INTRADAY_RETURN"].gt(0).astype(float)
    ).groupby("DATE", sort=False)["_POSITIVE"].transform("mean")
    out["MARKET_MEDIAN_INTRADAY"] = market_median
    out["MARKET_BREADTH"] = market_breadth
    out["RELATIVE_INTRADAY_RETURN"] = out["INTRADAY_RETURN"] - market_median

    coverage = out[FEATURES].notna().mean(axis=1)
    out["MODEL_FEATURE_COVERAGE"] = coverage
    out["MODEL_FEATURE_GATE"] = coverage.ge(MIN_FEATURE_COVERAGE)
    target = _number(out[TARGET])
    out["MODEL_TARGET"] = target
    # The model's label is same-session open-to-close on the next NSE session.
    # This avoids using an unadjusted prior-close denominator for the target.
    return out


def add_top20_labels(rows: pd.DataFrame) -> pd.DataFrame:
    """Label the next-session top quintile within each predictor-date liquid universe."""
    out = rows.copy()
    thresholds = out.groupby("DATE", sort=False)["MODEL_TARGET"].transform(
        lambda values: values.quantile(0.80)
    )
    out["IS_TOP20"] = out["MODEL_TARGET"].ge(thresholds).astype("int8")
    return out


def sample_training_rows(rows: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Bound runtime while preserving representation from each exchange session."""
    samples = []
    for _, group in rows.groupby("DATE", sort=True):
        count = min(MAX_ROWS_PER_SESSION, len(group))
        samples.append(group.sample(n=count, random_state=seed))
    if not samples:
        return rows.iloc[0:0].copy()
    return pd.concat(samples, ignore_index=True)


def make_models(seed: int) -> tuple[HistGradientBoostingRegressor, HistGradientBoostingClassifier]:
    regressor = HistGradientBoostingRegressor(
        loss="absolute_error",
        learning_rate=0.05,
        max_iter=100,
        max_leaf_nodes=15,
        min_samples_leaf=35,
        l2_regularization=2.0,
        early_stopping=False,
        random_state=seed,
    )
    classifier = HistGradientBoostingClassifier(
        learning_rate=0.05,
        max_iter=100,
        max_leaf_nodes=15,
        min_samples_leaf=35,
        l2_regularization=2.0,
        early_stopping=False,
        random_state=seed,
    )
    return regressor, classifier


def fit_pair(train: pd.DataFrame, seed: int) -> tuple[Any, Any]:
    sampled = sample_training_rows(train, seed)
    if sampled.empty or sampled["IS_TOP20"].nunique() < 2:
        raise ValueError("Training sample does not contain both top-quintile classes")
    x = sampled[FEATURES]
    regressor, classifier = make_models(seed)
    regressor.fit(x, sampled["MODEL_TARGET"])
    classifier.fit(x, sampled["IS_TOP20"].astype(int))
    return regressor, classifier


def _logit(probabilities: np.ndarray) -> np.ndarray:
    clipped = np.clip(np.asarray(probabilities, dtype=float), 1e-5, 1 - 1e-5)
    return np.log(clipped / (1 - clipped)).reshape(-1, 1)


def _folds(dates: list[pd.Timestamp]) -> list[tuple[list[pd.Timestamp], list[pd.Timestamp]]]:
    if len(dates) < 210:
        return []
    validation_count = min(VALIDATION_SESSIONS, max(45, len(dates) // 5))
    start = len(dates) - validation_count
    validation_dates = dates[start:]
    chunks = [part for part in np.array_split(np.asarray(validation_dates, dtype=object), FOLD_COUNT) if len(part)]
    result = []
    date_positions = {day: index for index, day in enumerate(dates)}
    for chunk in chunks:
        test_dates = list(chunk)
        first_test = date_positions[test_dates[0]]
        # Purge one predictor session: its next-session label would not yet
        # have matured at the pre-open forecast cutoff of the first test date.
        last_train_position = first_test - 2
        if last_train_position < 100:
            continue
        train_dates = dates[:last_train_position + 1]
        result.append((train_dates, test_dates))
    return result


def _daily_topk(rows: pd.DataFrame, score_col: str, target_col: str, k: int = 5) -> dict[str, float]:
    results = {}
    for day, group in rows.groupby("DATE", sort=True):
        eligible = group.dropna(subset=[score_col, target_col])
        if eligible.empty:
            continue
        chosen = eligible.nlargest(min(k, len(eligible)), score_col)
        results[str(pd.Timestamp(day).date())] = float(chosen[target_col].mean())
    return results




DISCOVERY_PROXY_WEIGHTS = {
    "acceleration": 0.20,
    "relative_volume": 0.18,
    "relative_turnover": 0.18,
    "momentum_5d": 0.12,
    "momentum_20d": 0.06,
    "breakout": 0.12,
    "close_location": 0.08,
    "volatility_scaled_momentum": 0.06,
}
MIN_REPEATABILITY_HOLDOUT_SESSIONS = 30
REPEATABILITY_BLOCKS = 3
MIN_POSITIVE_LIFT_DAYS_PCT = 60.0


def _column_or_nan(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame.columns:
        return pd.Series(np.nan, index=frame.index, dtype="float64")
    return _number(frame[column])


def _discovery_radar_reconstruction_score(frame: pd.DataFrame) -> pd.Series:
    """Reconstruct a point-in-time Discovery Radar proxy for historical comparison.

    Historical sidecars do not retain the original legacy RADAR_SCORE. This
    weighted eight-feature reconstruction uses only each session's known
    technical/participation inputs and is explicitly not represented as the
    original published Radar score.
    """
    dates = pd.to_datetime(frame["DATE"], errors="coerce").dt.normalize()
    raw = {
        "acceleration": _column_or_nan(frame, "DAILY_RET")
        - _column_or_nan(frame, "MOMENTUM_5").div(5.0),
        "relative_volume": _column_or_nan(frame, "REL_VOL20"),
        "relative_turnover": _column_or_nan(frame, "REL_TURN20"),
        "momentum_5d": _column_or_nan(frame, "MOMENTUM_5"),
        "momentum_20d": _column_or_nan(frame, "MOMENTUM_20"),
        "breakout": _column_or_nan(frame, "BREAK20"),
        "close_location": _column_or_nan(frame, "CLOSE_LOCATION"),
        "volatility_scaled_momentum": _column_or_nan(frame, "MOMENTUM_5").div(
            _column_or_nan(frame, "VOLATILITY20").where(
                _column_or_nan(frame, "VOLATILITY20") > 0
            )
        ),
    }
    weighted_total = pd.Series(0.0, index=frame.index, dtype="float64")
    available_weight = pd.Series(0.0, index=frame.index, dtype="float64")
    for name, weight in DISCOVERY_PROXY_WEIGHTS.items():
        values = raw[name].replace([np.inf, -np.inf], np.nan)
        ranked = values.groupby(dates, sort=False).rank(method="average", pct=True)
        valid = ranked.notna()
        weighted_total = weighted_total.add(ranked.fillna(0.0) * weight)
        available_weight = available_weight.add(valid.astype(float) * weight)
    coverage = available_weight / float(sum(DISCOVERY_PROXY_WEIGHTS.values()))
    return (weighted_total / available_weight.replace(0, np.nan)).where(coverage >= 0.70)


def evaluate_strategy_competition(
    holdout: pd.DataFrame,
    *,
    top_k: int = 5,
    min_sessions: int = MIN_REPEATABILITY_HOLDOUT_SESSIONS,
    block_count: int = REPEATABILITY_BLOCKS,
) -> dict[str, Any]:
    """Compare model and simple ranking rules on the exact same untouched dates.

    The strongest simple rule is selected as the benchmark after scoring all
    rule baselines on the same final chronological holdout. The GB challenger
    is accepted only when it beats that benchmark overall, in every contiguous
    time block, and on at least 60% of individual holdout sessions.
    """
    required = {"DATE", "MODEL_TARGET", "PREDICTED_RETURN", "DAILY_RET", "MOMENTUM_5"}
    missing = required - set(holdout.columns)
    if missing:
        raise ValueError("Strategy holdout is missing fields: " + ", ".join(sorted(missing)))
    data = holdout.copy()
    data["DATE"] = pd.to_datetime(data["DATE"], errors="coerce").dt.normalize()
    data["_TARGET"] = _number(data["MODEL_TARGET"])
    data["_SCORE_GB"] = _number(data["PREDICTED_RETURN"])
    data["_SCORE_MOM5"] = _column_or_nan(data, "MOMENTUM_5")
    data["_SCORE_MOM20"] = _column_or_nan(data, "MOMENTUM_20")
    data["_SCORE_MEANREV1"] = -_column_or_nan(data, "DAILY_RET")
    data["_SCORE_MEANREV5"] = -_column_or_nan(data, "MOMENTUM_5")
    data["_SCORE_DISCOVERY_RADAR_PROXY"] = _discovery_radar_reconstruction_score(data)

    score_columns = {
        "gradient_boosting": "_SCORE_GB",
        "momentum_5d": "_SCORE_MOM5",
        "momentum_20d": "_SCORE_MOM20",
        "mean_reversion_1d": "_SCORE_MEANREV1",
        "mean_reversion_5d": "_SCORE_MEANREV5",
        "discovery_radar_reconstruction_proxy": "_SCORE_DISCOVERY_RADAR_PROXY",
    }
    # Each strategy sees exactly the same securities and target rows on each
    # holdout date. This avoids accidental score advantages from coverage gaps.
    common = data.dropna(subset=["DATE", "_TARGET"] + list(score_columns.values())).copy()
    daily: dict[str, dict[pd.Timestamp, float]] = {name: {} for name in score_columns}
    for session, group in common.groupby("DATE", sort=True):
        if len(group) < top_k:
            continue
        for name, score_column in score_columns.items():
            chosen = group.nlargest(top_k, score_column)
            daily[name][pd.Timestamp(session)] = float(chosen["_TARGET"].mean())

    shared_dates = sorted(
        set.intersection(*(set(values) for values in daily.values()))
    ) if daily else []
    if not shared_dates:
        return {
            "status": "insufficient_common_holdout",
            "holdoutSessions": 0,
            "topK": top_k,
            "leaderboard": [],
            "repeatabilityGate": {
                "passed": False,
                "reason": "No common holdout sessions had sufficient feature coverage for every strategy.",
                "selectedModel": None,
            },
            "methodology": "All strategies must rank the same securities on the same final-fold dates.",
        }

    ordered_baselines = [
        "momentum_5d",
        "momentum_20d",
        "mean_reversion_1d",
        "mean_reversion_5d",
        "discovery_radar_reconstruction_proxy",
    ]
    means = {
        name: float(np.mean([daily[name][day] for day in shared_dates]))
        for name in score_columns
    }
    best_baseline = max(ordered_baselines, key=lambda name: means[name])
    blocks = [
        [pd.Timestamp(day) for day in chunk]
        for chunk in np.array_split(np.asarray(shared_dates, dtype=object), block_count)
        if len(chunk)
    ]
    block_comparisons = []
    positive_blocks = 0
    for index, block in enumerate(blocks, start=1):
        gb_mean = float(np.mean([daily["gradient_boosting"][day] for day in block]))
        baseline_mean = float(np.mean([daily[best_baseline][day] for day in block]))
        lift_pp = (gb_mean - baseline_mean) * 100.0
        positive_blocks += int(lift_pp > 0)
        block_comparisons.append({
            "block": index,
            "sessions": len(block),
            "start": block[0].date().isoformat(),
            "end": block[-1].date().isoformat(),
            "gradientBoostingMeanReturnPct": gb_mean * 100.0,
            "bestBaselineMeanReturnPct": baseline_mean * 100.0,
            "liftPercentagePoints": lift_pp,
        })

    daily_lifts = np.asarray([
        daily["gradient_boosting"][day] - daily[best_baseline][day]
        for day in shared_dates
    ], dtype=float)
    positive_lift_days_pct = float(np.mean(daily_lifts > 0) * 100.0)
    overall_lift_pp = (means["gradient_boosting"] - means[best_baseline]) * 100.0
    enough_sessions = len(shared_dates) >= min_sessions
    overall_pass = overall_lift_pp > 0
    blocks_pass = len(blocks) == block_count and positive_blocks == block_count
    days_pass = positive_lift_days_pct >= MIN_POSITIVE_LIFT_DAYS_PCT
    passed = bool(enough_sessions and overall_pass and blocks_pass and days_pass)

    leaderboard = []
    for name in sorted(score_columns, key=lambda item: means[item], reverse=True):
        results = np.asarray([daily[name][day] for day in shared_dates], dtype=float)
        leaderboard.append({
            "strategy": name,
            "role": "ML challenger" if name == "gradient_boosting" else "rule-based benchmark",
            "topKMeanReturnPct": means[name] * 100.0,
            "positiveSessionPct": float(np.mean(results > 0) * 100.0),
            "medianSessionReturnPct": float(np.median(results) * 100.0),
            "sessions": len(results),
        })

    gate_reasons = []
    if not enough_sessions:
        gate_reasons.append(
            f"Only {len(shared_dates)} common final-holdout sessions; at least {min_sessions} are required."
        )
    if not overall_pass:
        gate_reasons.append("Gradient boosting did not beat the strongest rule-based benchmark overall.")
    if not blocks_pass:
        gate_reasons.append(
            f"Gradient boosting had positive lift in {positive_blocks}/{block_count} contiguous holdout blocks; all are required."
        )
    if not days_pass:
        gate_reasons.append(
            f"Positive daily lift occurred on {positive_lift_days_pct:.1f}% of sessions; at least {MIN_POSITIVE_LIFT_DAYS_PCT:.0f}% is required."
        )

    return {
        "status": "repeatable_edge_observed" if passed else "no_repeatable_edge",
        "holdoutSessions": len(shared_dates),
        "holdoutStart": shared_dates[0].date().isoformat(),
        "holdoutEnd": shared_dates[-1].date().isoformat(),
        "topK": top_k,
        "bestRuleBasedBenchmark": best_baseline,
        "leaderboard": leaderboard,
        "blocks": block_comparisons,
        "repeatabilityGate": {
            "passed": passed,
            "selectedModel": "gradient_boosting" if passed else None,
            "liftVsBestBaselinePercentagePoints": overall_lift_pp,
            "positiveLiftBlocks": positive_blocks,
            "requiredPositiveLiftBlocks": block_count,
            "positiveLiftDaysPct": positive_lift_days_pct,
            "requiredPositiveLiftDaysPct": MIN_POSITIVE_LIFT_DAYS_PCT,
            "minimumHoldoutSessions": min_sessions,
            "beatsBestBaselineOverall": overall_pass,
            "passedAllContiguousBlocks": blocks_pass,
            "passedPositiveDayThreshold": days_pass,
            "reasons": gate_reasons,
        },
        "methodology": (
            "All methods use the same final chronological holdout, same date/security rows, "
            "same next-session open-to-close target and daily Top-5 portfolio aggregation. "
            "The strongest rule-based benchmark is chosen from momentum, mean-reversion and "
            "a point-in-time Discovery Radar reconstruction proxy. Gradient boosting is "
            "selected only with positive overall lift, positive lift in all three contiguous "
            "holdout blocks, and positive lift on at least 60% of holdout sessions."
        ),
        "discoveryRadarProxyNote": (
            "Historical raw RADAR_SCORE is not available in the reconstructed sidecars. "
            "This comparator is a V3-weighted eight-feature historical reconstruction, "
            "not the exact legacy published Discovery Radar score."
        ),
    }

def evaluate_walk_forward(rows: pd.DataFrame) -> tuple[dict[str, Any], LogisticRegression | None]:
    dates = sorted(pd.to_datetime(rows["DATE"].unique()))
    folds = _folds(dates)
    if len(folds) < 3:
        return {
            "status": "insufficient_walk_forward_history",
            "folds": len(folds),
            "validation_sessions": 0,
            "reasons": ["At least three chronological, embargoed validation folds are required."],
        }, None

    oof_parts = []
    for fold_index, (train_dates, test_dates) in enumerate(folds, start=1):
        train = rows.loc[rows["DATE"].isin(train_dates)].copy()
        test = rows.loc[rows["DATE"].isin(test_dates)].copy()
        if train["DATE"].nunique() < 100 or test.empty:
            continue
        train = add_top20_labels(train)
        test = add_top20_labels(test)
        regressor, classifier = fit_pair(train, seed=20261216 + fold_index)
        test["PREDICTED_RETURN"] = regressor.predict(test[FEATURES])
        test["RAW_TOP20_PROBABILITY"] = classifier.predict_proba(test[FEATURES])[:, 1]
        test["FOLD"] = fold_index
        competition_columns = [
            "MOMENTUM_5", "MOMENTUM_20", "REL_VOL20", "REL_TURN20",
            "BREAK20", "CLOSE_LOCATION", "VOLATILITY20",
        ]
        retained_columns = [
            "DATE", "SYMBOL", "SERIES", "MODEL_TARGET", "IS_TOP20", "FOLD",
            "PREDICTED_RETURN", "RAW_TOP20_PROBABILITY", "DAILY_RET",
        ] + [column for column in competition_columns if column in test.columns]
        oof_parts.append(test[retained_columns])

    if len(oof_parts) < 3:
        return {
            "status": "insufficient_walk_forward_history",
            "folds": len(oof_parts),
            "validation_sessions": 0,
            "reasons": ["Chronological folds did not yield enough valid predictions."],
        }, None

    oof = pd.concat(oof_parts, ignore_index=True)
    calibration_rows = oof.loc[oof["FOLD"].lt(FOLD_COUNT)]
    holdout = oof.loc[oof["FOLD"].eq(FOLD_COUNT)].copy()
    if calibration_rows.empty or holdout.empty or calibration_rows["IS_TOP20"].nunique() < 2:
        return {
            "status": "insufficient_calibration_history",
            "folds": len(oof_parts),
            "validation_sessions": int(oof["DATE"].nunique()),
            "reasons": ["The calibration or final holdout segment is empty."],
        }, None

    calibrator = LogisticRegression(C=1.0, solver="lbfgs", max_iter=500)
    calibrator.fit(
        _logit(calibration_rows["RAW_TOP20_PROBABILITY"].to_numpy()),
        calibration_rows["IS_TOP20"].astype(int).to_numpy(),
    )
    holdout["CALIBRATED_TOP20_PROBABILITY"] = calibrator.predict_proba(
        _logit(holdout["RAW_TOP20_PROBABILITY"].to_numpy())
    )[:, 1]
    strategy_competition = evaluate_strategy_competition(holdout)

    y = holdout["MODEL_TARGET"].to_numpy(dtype=float)
    p = holdout["PREDICTED_RETURN"].to_numpy(dtype=float)
    labels = holdout["IS_TOP20"].to_numpy(dtype=int)
    probabilities = holdout["CALIBRATED_TOP20_PROBABILITY"].to_numpy(dtype=float)
    brier = float(brier_score_loss(labels, probabilities))
    base_rate = float(np.mean(labels))
    baseline_brier = base_rate * (1.0 - base_rate)
    brier_skill = 1.0 - brier / baseline_brier if baseline_brier > 0 else None
    auc = float(roc_auc_score(labels, probabilities)) if len(np.unique(labels)) > 1 else None
    rank_ic = float(holdout["PREDICTED_RETURN"].corr(holdout["MODEL_TARGET"], method="spearman"))
    top5_model = _daily_topk(holdout, "PREDICTED_RETURN", "MODEL_TARGET", 5)
    top5_baseline = _daily_topk(holdout, "DAILY_RET", "MODEL_TARGET", 5)
    shared_days = sorted(set(top5_model) & set(top5_baseline))
    model_top5_mean = float(np.mean([top5_model[d] for d in shared_days])) if shared_days else None
    baseline_top5_mean = float(np.mean([top5_baseline[d] for d in shared_days])) if shared_days else None
    top5_lift = (
        model_top5_mean - baseline_top5_mean
        if model_top5_mean is not None and baseline_top5_mean is not None else None
    )
    top5_probability_rows = []
    for _, group in holdout.groupby("DATE", sort=True):
        selected = group.nlargest(min(5, len(group)), "CALIBRATED_TOP20_PROBABILITY")
        top5_probability_rows.extend(selected["IS_TOP20"].astype(int).tolist())
    top5_probability_precision = (
        float(np.mean(top5_probability_rows)) if top5_probability_rows else None
    )
    abs_errors = np.abs(y - p)
    validation = {
        "status": "evaluated",
        "folds": len(oof_parts),
        "calibrationFolds": [int(x) for x in sorted(calibration_rows["FOLD"].unique())],
        "finalHoldoutFold": FOLD_COUNT,
        "validationSessions": int(holdout["DATE"].nunique()),
        "validationRows": int(len(holdout)),
        "maePct": float(mean_absolute_error(y, p) * 100.0),
        "medianAbsoluteErrorPct": float(np.median(abs_errors) * 100.0),
        "p75AbsoluteErrorPct": float(np.quantile(abs_errors, 0.75) * 100.0),
        "rankIcSpearman": rank_ic,
        "modelTop5MeanReturnPct": model_top5_mean * 100.0 if model_top5_mean is not None else None,
        "momentumBaselineTop5MeanReturnPct": baseline_top5_mean * 100.0 if baseline_top5_mean is not None else None,
        "top5LiftPercentagePoints": top5_lift * 100.0 if top5_lift is not None else None,
        "calibratedTop20Auc": auc,
        "calibratedTop20Brier": brier,
        "baseRateBrier": baseline_brier,
        "top20BrierSkill": brier_skill,
        "top5Top20Precision": top5_probability_precision,
        "top20BaseRate": base_rate,
        "predictionScope": "next NSE session open-to-close, relative to that session's opening price",
        "strategyCompetition": strategy_competition,
        "top5LiftVsBestBaselinePercentagePoints": (
            strategy_competition.get("repeatabilityGate", {}).get(
                "liftVsBestBaselinePercentagePoints"
            )
        ),
    }
    repeatability_passed = bool(
        strategy_competition.get("repeatabilityGate", {}).get("passed") is True
    )
    validation["researchAssessment"] = (
        "repeatable_edge_observed" if repeatability_passed
        else "insufficient_holdout_for_repeatability"
        if strategy_competition.get("status") == "insufficient_common_holdout"
        else "no_edge"
    )
    validation["repeatabilityGate"] = strategy_competition.get("repeatabilityGate", {})
    validation["releaseNote"] = (
        "An experimental forecast is published only when gradient boosting beats the strongest "
        "rule-based benchmark overall, in all three contiguous final-holdout blocks, and on at "
        "least 60% of individual holdout sessions. This is a research selection gate, not a "
        "production release or data-use authorisation."
    )
    return validation, calibrator


def _current_candidates(
    features: pd.DataFrame,
    sidecar_path: Path,
    latest_date: str,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if not sidecar_path.is_file():
        raise FileNotFoundError(f"Current discovery feature sidecar is missing: {sidecar_path}")
    payload = json.loads(sidecar_path.read_text(encoding="utf-8"))
    if payload.get("asOf") != latest_date:
        raise ValueError(
            f"Feature sidecar is stale: sidecar={payload.get('asOf')} panel={latest_date}"
        )
    source_rows = payload.get("rows")
    if not isinstance(source_rows, list) or len(source_rows) != int(payload.get("rowCount", -1)):
        raise ValueError("Current feature sidecar failed its row-count integrity check")

    candidates = pd.DataFrame(source_rows)
    if candidates.empty:
        return candidates, {"sidecarRows": 0, "smallMidEqRows": 0}
    required = {"SYMBOL", "SERIES", "ISIN", "MARKET_CAP_CLASS", "ASSET_CLASS"}
    if not required.issubset(candidates.columns):
        raise ValueError("Current feature sidecar is missing Small/Mid-cap identity fields")
    candidates["SYMBOL"] = candidates["SYMBOL"].astype("string").str.strip().str.upper()
    candidates["SERIES"] = candidates["SERIES"].astype("string").str.strip().str.upper()
    eligible = candidates.loc[
        candidates["SERIES"].eq("EQ")
        & candidates["ASSET_CLASS"].astype("string").str.strip().eq("Equity")
        & candidates["MARKET_CAP_CLASS"].astype("string").str.strip().isin(["Small Cap", "Mid Cap"])
        & candidates["ISIN"].astype("string").str.fullmatch(r"INE[A-Z0-9]{9}", na=False)
    ].copy()
    latest = features.loc[features["DATE"].eq(pd.Timestamp(latest_date))].copy()
    scored = latest.merge(
        eligible,
        on=KEYS,
        how="inner",
        suffixes=("", "_DISCOVERY"),
        validate="one_to_one",
    )
    if scored.empty:
        raise ValueError("No current Small/Mid-cap EQ discovery rows matched the latest NSE feature panel")
    for column in ["ISIN", "MARKET_CAP_CLASS", "ASSET_CLASS"]:
        discovery_column = column + "_DISCOVERY"
        scored["CANDIDATE_" + column] = (
            scored[discovery_column] if discovery_column in scored.columns
            else scored[column] if column in scored.columns else pd.NA
        )
    meta = {
        "sidecarRows": len(candidates),
        "smallMidEqRows": len(eligible),
        "matchedRows": len(scored),
        "rankSource": payload.get("rankSource"),
        "rankComparableToPublished": payload.get("rankComparableToPublished"),
        "marketCapAsOf": payload.get("marketCapAsOf"),
    }
    return scored, meta


def _next_session_target(root: Path, as_of: str) -> dict[str, Any]:
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    today = now.date()
    pre_open = (now.hour, now.minute) < (9, 15)
    calendar_path = root / "data" / "calendar" / "nse_cash_equity_calendar.json"
    if not calendar_path.is_file():
        return {
            "targetSession": None,
            "status": "calendar_unavailable",
            "message": "The official NSE cash-equity calendar is unavailable.",
            "calendarCoverageEnd": None,
        }

    calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage_end = str(calendar.get("coverageEnd") or "")
    holidays = {
        str(item.get("date")) for item in calendar.get("holidays", [])
        if isinstance(item, dict)
    }
    special = {
        str(item.get("date")) for item in calendar.get("specialSessions", [])
        if isinstance(item, dict)
    }

    def is_session(day: date) -> bool:
        value = day.isoformat()
        if value in special:
            return True
        return day.weekday() < 5 and value not in holidays

    if pre_open:
        target = today
        cutoff = "pre-open"
        if not is_session(target):
            return {
                "targetSession": None,
                "status": "non_trading_day",
                "message": "The official NSE calendar does not list a cash-equity session today.",
                "calendarCoverageEnd": coverage_end,
            }
        previous = target - timedelta(days=1)
        for _ in range(10):
            if is_session(previous):
                break
            previous = previous - timedelta(days=1)
        if pd.Timestamp(as_of).date() != previous:
            return {
                "targetSession": None,
                "status": "latest_session_stale",
                "message": f"Pre-open forecast requires the immediately preceding NSE session ({previous.isoformat()}); stored panel ends {as_of}.",
                "calendarCoverageEnd": coverage_end,
            }
    else:
        # After 09:15 a same-day pre-open forecast is no longer valid. On
        # weekends/holidays no regular-session forecast is emitted.
        if not is_session(today):
            return {
                "targetSession": None,
                "status": "non_trading_day",
                "message": "The official NSE calendar does not list a cash-equity session today.",
                "calendarCoverageEnd": coverage_end,
            }
        # Today's close must already be present before forecasting the next session.
        if pd.Timestamp(as_of).date() != today:
            return {
                "targetSession": None,
                "status": "latest_session_not_yet_collected",
                "message": "Today's NSE session is not yet present in the verified archive; no stale forecast is published.",
                "calendarCoverageEnd": coverage_end,
            }
        target = today + timedelta(days=1)
        for _ in range(10):
            if is_session(target):
                break
            target = target + timedelta(days=1)
        cutoff = "after-close"

    target_iso = target.isoformat()
    if coverage_end < target_iso:
        return {
            "targetSession": None,
            "status": "calendar_out_of_coverage",
            "message": "The published NSE cash-equity calendar does not yet cover the target session.",
            "calendarCoverageEnd": coverage_end,
        }
    return {
        "targetSession": target_iso,
        "status": "forecast_window_open",
        "cutoff": cutoff,
        "calendarCoverageEnd": coverage_end,
    }


def audit_experimental_source_readiness(
    readiness_path: Path,
    expected_latest_session: str,
    expected_session_count: int,
) -> dict[str, Any]:
    """Require raw-source integrity without borrowing the separate production gates.

    This checks that every raw NSE archive used to create the broad EQ training
    panel matches its manifest checksum and that the normalized panel has no
    duplicate keys or invalid OHLC prices. It deliberately does not require
    AMFI historical membership, corporate-action adjustment, or a training
    rights attestation; those remain separately disclosed and gated for
    production.
    """
    if not readiness_path.is_file():
        raise FileNotFoundError(
            f"Audited source-readiness report is missing: {readiness_path}"
        )
    report = json.loads(readiness_path.read_text(encoding="utf-8"))
    provenance = report.get("nse_source_provenance")
    price = report.get("price_panel")
    if not isinstance(provenance, dict) or not isinstance(price, dict):
        raise ValueError("Audited readiness report is missing NSE source provenance or price-panel metadata")

    checked = int(provenance.get("checked", -1))
    expected = int(provenance.get("expected", -1))
    missing = provenance.get("missing")
    mismatched = provenance.get("mismatched")
    if (
        provenance.get("all_verified") is not True
        or checked != expected_session_count
        or expected != expected_session_count
        or not isinstance(missing, list)
        or missing
        or not isinstance(mismatched, list)
        or mismatched
    ):
        raise ValueError(
            "Experimental model source gate failed: every raw NSE archive must "
            f"pass SHA-256/byte-count verification (checked={checked}, "
            f"expected={expected}, manifest_sessions={expected_session_count}, "
            f"missing={len(missing) if isinstance(missing, list) else 'invalid'}, "
            f"mismatched={len(mismatched) if isinstance(mismatched, list) else 'invalid'})."
        )

    latest_panel_session = str(price.get("latest_session") or "")
    normalized_sessions = int(price.get("normalized_sessions", -1))
    duplicates = int(price.get("duplicate_security_session_rows", -1))
    invalid_ohlc = int(price.get("rows_with_nonpositive_ohlc_or_previous_close", -1))
    eq_rows = int(price.get("mainboard_eq_rows", 0))
    if latest_panel_session != expected_latest_session:
        raise ValueError(
            "Experimental panel session differs from the verified NSE manifest: "
            f"{latest_panel_session} != {expected_latest_session}"
        )
    if normalized_sessions != expected_session_count:
        raise ValueError(
            "Experimental normalized panel session count differs from manifest: "
            f"{normalized_sessions} != {expected_session_count}"
        )
    if duplicates != 0 or invalid_ohlc != 0 or eq_rows <= 0:
        raise ValueError(
            "Experimental panel integrity gate failed: "
            f"duplicate_rows={duplicates}, invalid_ohlc_rows={invalid_ohlc}, "
            f"mainboard_eq_rows={eq_rows}."
        )

    return {
        "readinessReport": str(readiness_path),
        "rawSourceHashesVerified": True,
        "rawArchivesChecked": checked,
        "rawArchivesExpected": expected,
        "latestSession": latest_panel_session,
        "normalizedSessions": normalized_sessions,
        "duplicateRows": duplicates,
        "invalidOhlcRows": invalid_ohlc,
        "mainboardEqRows": eq_rows,
        "trainingRightsIndependentlyVerified": False,
        "productionAdmissionChanged": False,
    }


def build(panel_path: Path, sidecar_path: Path, root: Path, run_slot: str) -> dict[str, Any]:
    if not panel_path.is_file():
        raise FileNotFoundError(f"Audited NSE price panel not found: {panel_path}")
    manifest_path = root / "data" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_sessions = manifest.get("sessions", {})
    if not isinstance(manifest_sessions, dict) or not manifest_sessions:
        raise ValueError("Verified NSE session manifest is empty")
    manifest_latest = max(manifest_sessions)
    readiness_path = panel_path.parent / "training_readiness.json"
    readiness_audit = audit_experimental_source_readiness(
        readiness_path, manifest_latest, len(manifest_sessions)
    )
    panel = pd.read_parquet(panel_path)
    if panel.empty:
        raise ValueError("Audited NSE price panel is empty")
    features = add_research_features(panel)
    as_of = str(features["DATE"].max().date())
    sessions = sorted(pd.Timestamp(x) for x in features["DATE"].unique())
    latest_timestamp = pd.Timestamp(as_of)
    latest_features = features.loc[features["DATE"].eq(latest_timestamp)]
    if manifest_latest != as_of:
        raise ValueError(
            f"Price-panel latest date {as_of} does not match verified NSE manifest {manifest_latest}"
        )
    source_audit = {
        "manifestLatestSession": manifest_latest,
        "panelLatestSession": as_of,
        "panelRows": int(len(panel)),
        "panelSessions": int(len(sessions)),
        "pricePanelPath": str(panel_path),
        "source": "Verified NSE full Bhavcopy normalized Parquet",
        **readiness_audit,
    }

    # Do not spend time fitting a model when there is no valid next-session
    # forecast window (weekend, holiday, stale source, or post-cutoff data).
    target_meta = _next_session_target(root, as_of)
    if target_meta.get("targetSession") is None:
        return _json_value({
            "schemaVersion": 1,
            "model": "Athena Experimental Intraday Gradient Boosting",
            "modelVersion": "research-intraday-0.1",
            "status": target_meta["status"],
            "predictionStatus": "no_valid_forecast_window",
            "researchOnly": True,
            "modelTrained": False,
            "probabilitiesCalibratedForResearch": False,
            "productionRelease": False,
            "productionGateChanged": False,
            "asOf": as_of,
            "forecastDate": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            "targetSession": None,
            "runSlot": run_slot,
            "generatedAt": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(),
            "predictionScope": "Next NSE session open-to-close return.",
            "sourceAudit": source_audit,
            "training": {"status": "not_run", "reason": target_meta.get("message")},
            "validation": {"status": "not_run"},
            "universe": {"currentCandidatesScored": 0, "liquidCandidates": 0, "topFiveCount": 0},
            "candidates": [],
            "message": target_meta.get("message", "No valid forecast window is available."),
        })

    # Historical fit uses liquid main-board EQ rows. The current AMFI Small/Mid
    # classification is used only to filter today's candidate set, never joined
    # retrospectively to historical training rows.
    historical = features.loc[
        features["SERIES"].eq("EQ")
        & features["MODEL_TARGET"].notna()
        & features["LIQUIDITY_MED20_CR"].ge(MIN_TURNOVER_CR)
        & features["MODEL_FEATURE_GATE"]
        & features["MODEL_TARGET"].between(-0.35, 0.35)
    ].copy()
    if historical.empty:
        raise ValueError("No historical liquid EQ rows passed research-model feature and label gates")
    historical = add_top20_labels(historical)
    unique_sessions = sorted(pd.Timestamp(x) for x in historical["DATE"].unique())
    if len(historical) < 20000 or len(unique_sessions) < 210:
        raise ValueError(
            f"Insufficient history for experimental model: rows={len(historical)}, sessions={len(unique_sessions)}"
        )

    validation, calibrator = evaluate_walk_forward(historical)
    # Fit the final research model using all labels that have matured by the
    # latest stored session. The latest panel date itself has no forward label.
    final_train = historical.copy()
    if final_train["DATE"].max() >= latest_timestamp:
        final_train = final_train.loc[final_train["DATE"] < latest_timestamp].copy()
    final_train = add_top20_labels(final_train)
    if final_train["DATE"].nunique() < 150:
        raise ValueError("Final model has fewer than 150 matured training sessions")
    regressor, classifier = fit_pair(final_train, seed=20261216)

    scored, candidate_meta = _current_candidates(features, sidecar_path, as_of)
    if not scored.empty:
        scored = scored.loc[scored["MODEL_FEATURE_GATE"]].copy()
    if scored.empty:
        return _json_value({
            "schemaVersion": 1,
            "model": "Athena Experimental Intraday Gradient Boosting",
            "modelVersion": "research-intraday-0.1",
            "status": "no_eligible_candidates",
            "predictionStatus": "model_trained_no_current_candidates",
            "researchOnly": True,
            "modelTrained": True,
            "probabilitiesCalibratedForResearch": False,
            "productionRelease": False,
            "productionGateChanged": False,
            "asOf": as_of,
            "forecastDate": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            "targetSession": target_meta.get("targetSession"),
            "runSlot": run_slot,
            "generatedAt": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(),
            "predictionScope": "Next NSE session open-to-close return.",
            "training": {
                "rows": int(len(final_train)),
                "sessions": int(final_train["DATE"].nunique()),
                "featureCount": len(FEATURES),
                "features": FEATURES,
                "label": "next NSE session intraday close/open - 1",
                "labelsMaturedThrough": as_of,
                "usesHistoricalAMFICategories": False,
                "usesCorporateActionAdjustedClose": False,
                "trainingRightsStatus": "not verified by this experimental model; production rights gate remains unchanged",
            },
            "validation": validation,
            "universe": {
                "trainingUniverse": "Liquid NSE main-board EQ securities; no retrospective AMFI membership join.",
                "candidateUniverse": "Current-session, AMFI-labelled Small/Mid-cap main-board EQ discovery sidecar.",
                "minimumMedianTurnoverCr": MIN_TURNOVER_CR,
                **candidate_meta,
                "currentCandidatesScored": 0,
                "liquidCandidates": 0,
                "belowLiquidityFloor": 0,
                "topFiveCount": 0,
            },
            "candidates": [],
            "message": "The model trained, but no current Small/Mid-cap discovery rows passed the model's feature-coverage gate. No candidates were forced into the forecast.",
        })
    raw_prediction = regressor.predict(scored[FEATURES])
    prediction_lower, prediction_upper = final_train["MODEL_TARGET"].quantile([0.01, 0.99])
    scored["PREDICTION_CLIPPED"] = (
        (raw_prediction < prediction_lower) | (raw_prediction > prediction_upper)
    )
    scored["PREDICTED_RETURN"] = np.clip(
        raw_prediction, float(prediction_lower), float(prediction_upper)
    )
    scored["RAW_TOP20_PROBABILITY"] = classifier.predict_proba(scored[FEATURES])[:, 1]
    repeatability_passed = bool(
        validation.get("repeatabilityGate", {}).get("passed") is True
    )
    probability_valid = (
        repeatability_passed
        and validation.get("rankIcSpearman") is not None
        and float(validation["rankIcSpearman"]) > 0
        and calibrator is not None
        and validation.get("top20BrierSkill") is not None
        and float(validation["top20BrierSkill"]) > 0
        and validation.get("calibratedTop20Auc") is not None
        and float(validation["calibratedTop20Auc"]) > 0.52
    )
    if probability_valid:
        scored["TOP20_PROBABILITY"] = calibrator.predict_proba(
            _logit(scored["RAW_TOP20_PROBABILITY"].to_numpy())
        )[:, 1]
    else:
        scored["TOP20_PROBABILITY"] = np.nan

    # Risk-tier information remains separate from model output. The model cannot
    # override the existing entry-risk or paper-trade gates.
    scored["MEDIAN_TURNOVER_CR"] = _number(scored["MEDIAN_TURNOVER_CR"])
    scored["RISK_DISTANCE_PCT"] = (
        scored["MEDIAN_INTRADAY_RANGE_20"].clip(lower=0.005, upper=0.10) * 1.5 * 100
    )
    scored.loc[scored["MEDIAN_INTRADAY_RANGE_20"].isna(), "RISK_DISTANCE_PCT"] = np.nan
    liquidity_pool = scored.loc[scored["MEDIAN_TURNOVER_CR"].ge(MIN_TURNOVER_CR)].copy()
    liquidity_pool = liquidity_pool.sort_values(
        ["PREDICTED_RETURN", "TOP20_PROBABILITY", "MEDIAN_TURNOVER_CR"],
        ascending=[False, False, False],
        na_position="last",
    )
    top = liquidity_pool.head(5)
    interval = validation.get("p75AbsoluteErrorPct")
    predictions = []
    for rank, row in enumerate(
        top.to_dict("records") if repeatability_passed else [], start=1
    ):
        predicted_return_pct = float(row["PREDICTED_RETURN"] * 100.0)
        interval_pct = float(interval) if interval is not None else None
        predictions.append({
            "rank": rank,
            "symbol": str(row["SYMBOL"]),
            "series": str(row["SERIES"]),
            "isin": str(row.get("CANDIDATE_ISIN") or ""),
            "marketCapClass": str(row.get("CANDIDATE_MARKET_CAP_CLASS") or "Unverified"),
            "predictedIntradayReturnPct": round(predicted_return_pct, 3),
            "historicalP75AbsoluteErrorPct": (
                round(interval_pct, 3) if interval_pct is not None else None
            ),
            "predictionClippedToHistorical1st99thPercentile": bool(row.get("PREDICTION_CLIPPED", False)),
            "probTop20Pct": (
                round(float(row["TOP20_PROBABILITY"]) * 100.0, 2)
                if probability_valid and pd.notna(row["TOP20_PROBABILITY"]) else None
            ),
            "discoveryRank": _json_value(row.get("V3_RANK")),
            "radarScore": _json_value(row.get("RADAR_SCORE")),
            "medianTurnoverCr": _json_value(row.get("MEDIAN_TURNOVER_CR")),
            "liquidityStatus": (
                "passes research liquidity floor"
                if pd.notna(row.get("MEDIAN_TURNOVER_CR")) and float(row["MEDIAN_TURNOVER_CR"]) >= MIN_TURNOVER_CR
                else "below research liquidity floor"
            ),
            "entryPrice": None,
            "entryReference": "Next-session NSE opening price; not yet available at the pre-open forecast cutoff.",
            "riskDistancePct": (
                round(float(row["RISK_DISTANCE_PCT"]), 2)
                if pd.notna(row["RISK_DISTANCE_PCT"]) else None
            ),
            "stopLossPrice": None,
            "paperTradeEligible": False,
            "researchOnly": True,
        })

    forecast_available = target_meta.get("targetSession") is not None
    report = {
        "schemaVersion": 1,
        "model": "Athena Experimental Intraday Gradient Boosting",
        "modelVersion": "research-intraday-0.1",
        "status": (
            "research_predictions_available" if forecast_available and repeatability_passed
            else "no_edge" if forecast_available else target_meta["status"]
        ),
        "predictionStatus": (
            "experimental_research_only" if repeatability_passed
            else "no_edge" if forecast_available else "no_valid_forecast_window"
        ),
        "selectedModel": "gradient_boosting" if repeatability_passed else None,
        "researchOnly": True,
        "modelTrained": True,
        "probabilitiesCalibratedForResearch": bool(probability_valid),
        "productionRelease": False,
        "productionGateChanged": False,
        "asOf": as_of,
        "forecastDate": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
        "targetSession": target_meta.get("targetSession"),
        "runSlot": run_slot,
        "generatedAt": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(),
        "predictionScope": "Next NSE session open-to-close return. The opening price is not known at the pre-open forecast cutoff.",
        "universe": {
            "trainingUniverse": "Liquid NSE main-board EQ securities; no retrospective AMFI membership join.",
            "candidateUniverse": "Current-session, AMFI-labelled Small/Mid-cap main-board EQ discovery sidecar.",
            "minimumMedianTurnoverCr": MIN_TURNOVER_CR,
            **candidate_meta,
            "currentCandidatesScored": int(len(scored)),
            "liquidCandidates": int(len(liquidity_pool)),
            "belowLiquidityFloor": int(len(scored) - len(liquidity_pool)),
            "topFiveCount": int(len(predictions)),
            "forecastSuppressionReason": (
                None if repeatability_passed else
                "NO EDGE: gradient boosting did not beat the strongest rule-based benchmark "
                "with positive lift in every contiguous holdout block and at least 60% of sessions."
            ),
        },
        "training": {
            "rows": int(len(final_train)),
            "sessions": int(final_train["DATE"].nunique()),
            "featureCount": len(FEATURES),
            "features": FEATURES,
            "label": "next NSE session intraday close/open - 1",
            "labelsMaturedThrough": as_of,
            "usesHistoricalAMFICategories": False,
            "usesCorporateActionAdjustedClose": False,
            "trainingRightsStatus": "not verified by this experimental model; production rights gate remains unchanged",
        },
        "validation": validation,
        "predictionMethod": {
            "regressor": "HistGradientBoostingRegressor(loss=absolute_error), clipped to the final training-label 1st/99th percentiles",
            "predictionClipBoundsPct": [
                round(float(prediction_lower) * 100.0, 3),
                round(float(prediction_upper) * 100.0, 3),
            ],
            "top20Classifier": "HistGradientBoostingClassifier",
            "probabilityCalibration": "Platt logistic calibration using earlier out-of-sample folds; probabilities withheld unless final chronological holdout shows positive Brier skill and positive ranking evidence.",
            "temporalPolicy": "Three chronological folds with a one-session label-maturity embargo; final fold is untouched by the calibrator.",
            "selectionPolicy": "NO EDGE unless gradient boosting beats momentum, mean-reversion and the historical Discovery Radar reconstruction proxy on the same final holdout, with positive lift in all three contiguous blocks and at least 60% of holdout sessions.",
            "sampling": f"Maximum {MAX_ROWS_PER_SESSION} training rows per exchange session, deterministic random seed.",
        },
        "limitations": [
            "Experimental research output only; not an investment recommendation or execution instruction.",
            "Daily Bhavcopy does not contain bid/ask spread, depth, queue position, market impact or live price-band status.",
            "Intraday target is measured from the next session's opening price; no pre-open entry or predicted closing price is invented.",
            "The experimental model does not certify data-use permissions. The separate production model and its rights, corporate-action and point-in-time gates remain unchanged.",
            "Current Small/Mid-cap classification is used only for today's candidate filter; historical training is broad liquid EQ and does not claim historical market-cap membership.",
        ],
        "candidates": predictions if forecast_available else [],
        "message": (
            "Experimental gradient-boosting forecast passed the repeatability gate."
            if forecast_available and repeatability_passed
            else "NO EDGE: no predictive candidates are published because gradient boosting did not demonstrate a repeatable advantage over the strongest simple benchmark."
            if forecast_available
            else target_meta.get("message", "No forecast window is available.")
        ),
    }
    return _json_value(report)


def write_outputs(report: dict[str, Any], root: Path, run_slot: str) -> dict[str, str]:
    prediction_dir = root / "data" / "predictions"
    archive_dir = prediction_dir / "daily"
    archive_dir.mkdir(parents=True, exist_ok=True)
    prediction_dir.mkdir(parents=True, exist_ok=True)
    dashboard_dir = root / "dashboard"
    dashboard_dir.mkdir(parents=True, exist_ok=True)
    archive_name = (
        f"{report.get('asOf', 'unknown')}-{report.get('targetSession') or 'no-target'}-{run_slot}.json"
    )
    archive_path = archive_dir / archive_name
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if archive_path.exists():
        existing = archive_path.read_text(encoding="utf-8")
        if existing != payload:
            archive_name = (
                f"{report.get('asOf', 'unknown')}-{report.get('targetSession') or 'no-target'}-"
                f"{run_slot}-{datetime.now().strftime('%H%M%S')}.json"
            )
            archive_path = archive_dir / archive_name
    archive_path.write_text(payload, encoding="utf-8")
    (prediction_dir / "current.json").write_text(payload, encoding="utf-8")
    (dashboard_dir / "research_predictions.json").write_text(payload, encoding="utf-8")
    return {
        "archive": str(archive_path.relative_to(root)),
        "current": str((prediction_dir / "current.json").relative_to(root)),
        "dashboard": str((dashboard_dir / "research_predictions.json").relative_to(root)),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--panel", type=Path, default=ROOT / "build" / "athena-audit" / "price_panel_audit.parquet")
    parser.add_argument("--sidecar", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--run-slot", default="manual")
    parser.add_argument("--output-report", type=Path, default=None)
    args = parser.parse_args()

    manifest = json.loads((args.root / "data" / "manifest.json").read_text(encoding="utf-8"))
    sessions = manifest.get("sessions", {})
    latest = max(sessions) if sessions else None
    if not latest:
        raise SystemExit("Verified NSE session manifest is empty")
    sidecar = args.sidecar or (
        args.root / "data" / "shadow" / "features" / "daily" / f"{latest}-v3.2.json"
    )
    report = build(args.panel, sidecar, args.root, args.run_slot)
    paths = write_outputs(report, args.root, args.run_slot)
    if args.output_report:
        args.output_report.parent.mkdir(parents=True, exist_ok=True)
        args.output_report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    print(json.dumps({
        "status": report["status"],
        "prediction_status": report["predictionStatus"],
        "as_of": report["asOf"],
        "target_session": report["targetSession"],
        "training_rows": report["training"]["rows"],
        "training_sessions": report["training"]["sessions"],
        "validation": report["validation"],
        "candidate_count": len(report["candidates"]),
        "selected_model": report.get("selectedModel"),
        "repeatability_gate": report.get("validation", {}).get("repeatabilityGate"),
        "probabilities_calibrated_for_research": report["probabilitiesCalibratedForResearch"],
        "paths": paths,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
