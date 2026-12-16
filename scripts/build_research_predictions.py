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
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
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


def fit_alternative_regressors(train: pd.DataFrame, seed: int) -> dict[str, Any]:
    """Fit independent tree and linear challengers on the same bounded sample."""
    sampled = sample_training_rows(train, seed)
    if sampled.empty:
        raise ValueError("No sampled rows available for challenger regressors")
    x = sampled[FEATURES]
    y = sampled["MODEL_TARGET"]
    extra_trees = make_pipeline(
        SimpleImputer(strategy="median"),
        ExtraTreesRegressor(
            n_estimators=60,
            min_samples_leaf=25,
            max_features=0.8,
            n_jobs=-1,
            random_state=seed,
        ),
    )
    ridge = make_pipeline(
        SimpleImputer(strategy="median"),
        StandardScaler(),
        Ridge(alpha=10.0),
    )
    extra_trees.fit(x, y)
    ridge.fit(x, y)
    return {"extra_trees": extra_trees, "ridge": ridge}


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


def _mean_daily_rank_ic(rows: pd.DataFrame, score_col: str) -> float | None:
    values = []
    for _, day in rows.groupby("DATE", sort=True):
        sample = day[[score_col, "MODEL_TARGET"]].dropna()
        if len(sample) < 5:
            continue
        correlation = sample[score_col].corr(sample["MODEL_TARGET"], method="spearman")
        if pd.notna(correlation):
            values.append(float(correlation))
    return float(np.mean(values)) if values else None


def _mean_daily_top5_return(rows: pd.DataFrame, score_col: str) -> tuple[float | None, int]:
    daily = _daily_topk(rows, score_col, "MODEL_TARGET", 5)
    return (float(np.mean(list(daily.values()))) if daily else None, len(daily))


def evaluate_walk_forward(rows: pd.DataFrame) -> tuple[dict[str, Any], LogisticRegression | None]:
    """Run a three-way challenger tournament with a locked final chronological holdout.

    Model and baseline selection use folds 1-2 only. Fold 3 is touched once to
    accept or reject the selected challenger. No retry-selection on the final
    holdout is allowed. A model must beat the strongest simple momentum baseline
    in both periods, have positive daily rank IC, and produce positive mean
    Top-5 realised returns before it can publish a forecast.
    """
    dates = sorted(pd.to_datetime(rows["DATE"].unique()))
    folds = _folds(dates)
    if len(folds) < 3:
        return {
            "status": "insufficient_walk_forward_history",
            "folds": len(folds),
            "validationSessions": 0,
            "championModel": None,
            "championValidated": False,
            "researchAssessment": "not_yet_validated",
            "reasons": ["At least three chronological, embargoed validation folds are required."],
        }, None

    model_columns = {
        "hist_gradient_boosting": "SCORE_HIST",
        "extra_trees": "SCORE_EXTRA_TREES",
        "ridge": "SCORE_RIDGE",
    }
    baseline_columns = {
        "one_session_momentum": "DAILY_RET",
        "five_session_momentum": "MOMENTUM_5",
        "twenty_session_momentum": "MOMENTUM_20",
    }
    oof_parts = []
    for fold_index, (train_dates, test_dates) in enumerate(folds, start=1):
        train = rows.loc[rows["DATE"].isin(train_dates)].copy()
        test = rows.loc[rows["DATE"].isin(test_dates)].copy()
        if train["DATE"].nunique() < 100 or test.empty:
            continue
        train = add_top20_labels(train)
        test = add_top20_labels(test)
        hgb_regressor, classifier = fit_pair(train, seed=20261216 + fold_index)
        alternatives = fit_alternative_regressors(train, seed=20261216 + fold_index)
        test["SCORE_HIST"] = hgb_regressor.predict(test[FEATURES])
        test["SCORE_EXTRA_TREES"] = alternatives["extra_trees"].predict(test[FEATURES])
        test["SCORE_RIDGE"] = alternatives["ridge"].predict(test[FEATURES])
        test["RAW_TOP20_PROBABILITY"] = classifier.predict_proba(test[FEATURES])[:, 1]
        test["FOLD"] = fold_index
        columns = [
            "DATE", "SYMBOL", "SERIES", "MODEL_TARGET", "IS_TOP20", "FOLD",
            "RAW_TOP20_PROBABILITY", "DAILY_RET", "MOMENTUM_5", "MOMENTUM_20",
            *model_columns.values(),
        ]
        oof_parts.append(test[columns])

    if len(oof_parts) < 3:
        return {
            "status": "insufficient_walk_forward_history",
            "folds": len(oof_parts),
            "validationSessions": 0,
            "championModel": None,
            "championValidated": False,
            "researchAssessment": "not_yet_validated",
            "reasons": ["Chronological folds did not yield enough valid challenger predictions."],
        }, None

    oof = pd.concat(oof_parts, ignore_index=True)
    selection = oof.loc[oof["FOLD"].lt(FOLD_COUNT)].copy()
    holdout = oof.loc[oof["FOLD"].eq(FOLD_COUNT)].copy()
    if (
        selection.empty
        or holdout.empty
        or selection["IS_TOP20"].nunique() < 2
        or not {1, 2, 3}.issubset(set(oof["FOLD"].unique()))
    ):
        return {
            "status": "insufficient_calibration_history",
            "folds": len(oof_parts),
            "validationSessions": int(oof["DATE"].nunique()),
            "championModel": None,
            "championValidated": False,
            "researchAssessment": "not_yet_validated",
            "reasons": ["The selection folds or final untouched holdout are incomplete."],
        }, None

    # Lock the strongest simple baseline using selection folds only.
    baseline_selection = {
        name: _mean_daily_top5_return(selection, column)
        for name, column in baseline_columns.items()
    }
    usable_baselines = {
        name: value for name, value in baseline_selection.items()
        if value[0] is not None and value[1] >= 20
    }
    if not usable_baselines:
        return {
            "status": "insufficient_baseline_history",
            "folds": len(oof_parts),
            "validationSessions": int(holdout["DATE"].nunique()),
            "championModel": None,
            "championValidated": False,
            "researchAssessment": "not_yet_validated",
            "reasons": ["No momentum baseline has enough complete selection-fold sessions."],
        }, None
    locked_baseline = max(usable_baselines, key=lambda name: usable_baselines[name][0])
    selection_baseline_return, selection_baseline_sessions = usable_baselines[locked_baseline]
    holdout_baseline_return, holdout_baseline_sessions = _mean_daily_top5_return(
        holdout, baseline_columns[locked_baseline]
    )

    challenger_metrics = []
    for model_name, score_column in model_columns.items():
        selection_return, selection_sessions = _mean_daily_top5_return(selection, score_column)
        holdout_return, holdout_sessions = _mean_daily_top5_return(holdout, score_column)
        selection_ic = _mean_daily_rank_ic(selection, score_column)
        holdout_ic = _mean_daily_rank_ic(holdout, score_column)
        selection_lift = (
            selection_return - selection_baseline_return
            if selection_return is not None else None
        )
        holdout_lift = (
            holdout_return - holdout_baseline_return
            if holdout_return is not None and holdout_baseline_return is not None else None
        )
        selection_pass = bool(
            selection_sessions >= 20
            and selection_return is not None and selection_return > 0
            and selection_lift is not None and selection_lift > 0
            and selection_ic is not None and selection_ic > 0
        )
        holdout_pass = bool(
            holdout_sessions >= 20
            and holdout_return is not None and holdout_return > 0
            and holdout_lift is not None and holdout_lift > 0
            and holdout_ic is not None and holdout_ic > 0
        )
        challenger_metrics.append({
            "model": model_name,
            "selectionTop5MeanReturnPct": (
                selection_return * 100.0 if selection_return is not None else None
            ),
            "selectionTop5LiftVsLockedBaselinePp": (
                selection_lift * 100.0 if selection_lift is not None else None
            ),
            "selectionRankIcSpearman": selection_ic,
            "selectionSessions": selection_sessions,
            "selectionPass": selection_pass,
            "holdoutTop5MeanReturnPct": (
                holdout_return * 100.0 if holdout_return is not None else None
            ),
            "holdoutTop5LiftVsLockedBaselinePp": (
                holdout_lift * 100.0 if holdout_lift is not None else None
            ),
            "holdoutRankIcSpearman": holdout_ic,
            "holdoutSessions": holdout_sessions,
            "holdoutPass": holdout_pass,
        })

    # Select once using folds 1-2. The selected model cannot be replaced after
    # viewing fold 3, even if another challenger happens to look better there.
    selection_order = sorted(
        challenger_metrics,
        key=lambda item: (
            item["selectionTop5LiftVsLockedBaselinePp"]
            if item["selectionTop5LiftVsLockedBaselinePp"] is not None else -math.inf
        ),
        reverse=True,
    )
    selected = selection_order[0] if selection_order else None
    selected_model = selected["model"] if selected else None
    champion_validated = bool(
        selected
        and selected["selectionPass"]
        and selected["holdoutPass"]
    )
    champion_model = selected_model if champion_validated else None
    selected_column = model_columns.get(selected_model) if selected_model else None
    selected_holdout_return = (
        selected["holdoutTop5MeanReturnPct"] / 100.0
        if selected and selected["holdoutTop5MeanReturnPct"] is not None else None
    )
    selected_holdout_ic = selected["holdoutRankIcSpearman"] if selected else None
    selected_holdout_lift = (
        selected["holdoutTop5LiftVsLockedBaselinePp"] / 100.0
        if selected and selected["holdoutTop5LiftVsLockedBaselinePp"] is not None else None
    )
    holdout_score = holdout[selected_column] if selected_column else pd.Series(dtype=float)
    holdout_target = holdout["MODEL_TARGET"].to_numpy(dtype=float)
    holdout_prediction = holdout_score.to_numpy(dtype=float) if selected_column else np.array([])
    absolute_errors = (
        np.abs(holdout_target - holdout_prediction)
        if selected_column else np.array([])
    )

    # Calibrate only the HGB classifier from earlier out-of-fold predictions.
    # Probabilities remain unavailable unless the validated champion is HGB
    # and the untouched final holdout demonstrates positive Brier skill.
    calibration_rows = oof.loc[oof["FOLD"].lt(FOLD_COUNT)]
    calibrator: LogisticRegression | None = None
    if not calibration_rows.empty and calibration_rows["IS_TOP20"].nunique() >= 2:
        calibrator = LogisticRegression(C=1.0, solver="lbfgs", max_iter=500)
        calibrator.fit(
            _logit(calibration_rows["RAW_TOP20_PROBABILITY"].to_numpy()),
            calibration_rows["IS_TOP20"].astype(int).to_numpy(),
        )
    brier = base_rate = baseline_brier = brier_skill = auc = top5_probability_precision = None
    if calibrator is not None and not holdout.empty:
        holdout["CALIBRATED_TOP20_PROBABILITY"] = calibrator.predict_proba(
            _logit(holdout["RAW_TOP20_PROBABILITY"].to_numpy())
        )[:, 1]
        labels = holdout["IS_TOP20"].to_numpy(dtype=int)
        probabilities = holdout["CALIBRATED_TOP20_PROBABILITY"].to_numpy(dtype=float)
        brier = float(brier_score_loss(labels, probabilities))
        base_rate = float(np.mean(labels))
        baseline_brier = base_rate * (1.0 - base_rate)
        brier_skill = 1.0 - brier / baseline_brier if baseline_brier > 0 else None
        auc = (
            float(roc_auc_score(labels, probabilities))
            if len(np.unique(labels)) > 1 else None
        )
        probability_rows = []
        for _, day in holdout.groupby("DATE", sort=True):
            chosen = day.nlargest(min(5, len(day)), "CALIBRATED_TOP20_PROBABILITY")
            probability_rows.extend(chosen["IS_TOP20"].astype(int).tolist())
        top5_probability_precision = (
            float(np.mean(probability_rows)) if probability_rows else None
        )

    validation = {
        "status": "evaluated",
        "folds": len(oof_parts),
        "selectionFolds": [1, 2],
        "finalHoldoutFold": FOLD_COUNT,
        "validationSessions": int(holdout["DATE"].nunique()),
        "validationRows": int(len(holdout)),
        "selectionBaseline": locked_baseline,
        "selectionBaselineTop5MeanReturnPct": selection_baseline_return * 100.0,
        "holdoutBaselineTop5MeanReturnPct": (
            holdout_baseline_return * 100.0 if holdout_baseline_return is not None else None
        ),
        "selectedBeforeHoldout": selected_model,
        "championModel": champion_model,
        "championValidated": champion_validated,
        "maePct": float(mean_absolute_error(holdout_target, holdout_prediction) * 100.0)
            if selected_column and len(holdout_prediction) else None,
        "medianAbsoluteErrorPct": float(np.median(absolute_errors) * 100.0)
            if len(absolute_errors) else None,
        "p75AbsoluteErrorPct": float(np.quantile(absolute_errors, 0.75) * 100.0)
            if len(absolute_errors) else None,
        "rankIcSpearman": selected_holdout_ic,
        "modelTop5MeanReturnPct": (
            selected_holdout_return * 100.0 if selected_holdout_return is not None else None
        ),
        "momentumBaselineTop5MeanReturnPct": (
            holdout_baseline_return * 100.0 if holdout_baseline_return is not None else None
        ),
        "top5LiftPercentagePoints": (
            selected_holdout_lift * 100.0 if selected_holdout_lift is not None else None
        ),
        "histGradientClassifierTop20Auc": auc,
        "histGradientClassifierTop20Brier": brier,
        "baseRateBrier": baseline_brier,
        "top20BrierSkill": brier_skill,
        "histGradientClassifierTop5Top20Precision": top5_probability_precision,
        "top20BaseRate": base_rate,
        "challengerTournament": {
            "status": "champion_validated" if champion_validated else "no_edge",
            "selectionBaseline": locked_baseline,
            "selectionBaselineTop5MeanReturnPct": selection_baseline_return * 100.0,
            "holdoutBaselineTop5MeanReturnPct": (
                holdout_baseline_return * 100.0 if holdout_baseline_return is not None else None
            ),
            "selectedBeforeHoldout": selected_model,
            "champion": champion_model,
            "models": selection_order,
            "decisionRule": (
                "Select once on folds 1-2. Require positive Top-5 return, positive lift "
                "versus the locked strongest momentum baseline, and positive mean daily "
                "rank IC in both selection and untouched final holdout fold 3. No fallback "
                "to another challenger after inspecting the final holdout."
            ),
        },
        "predictionScope": "next NSE session open-to-close, relative to that session's opening price",
        "researchAssessment": (
            "promising_initial_evidence" if champion_validated else "no_edge"
        ),
        "releaseNote": (
            "Research champion selected on earlier folds and independently accepted on an untouched final holdout. "
            "This remains experimental; continuing forward validation is required."
            if champion_validated else
            "No challenger passed the predeclared selection and untouched-holdout acceptance rules. No numerical forecast is published."
        ),
    }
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
    """Require source integrity plus explicit rights and action coverage before any fit.

    The experimental label is still a model-training use of NSE data. A research-only
    label does not waive source licensing or corporate-action integrity requirements.
    Historical AMFI membership is not required by this broad-EQ training design, but
    current candidate filtering remains Small/Mid-cap only.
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

    dataset = report.get("dataset") if isinstance(report.get("dataset"), dict) else {}
    rights = report.get("data_rights") if isinstance(report.get("data_rights"), dict) else {}
    action_coverage = (
        dataset.get("corporate_action_coverage")
        if isinstance(dataset.get("corporate_action_coverage"), dict) else {}
    )
    rights_verified = bool(
        rights.get("training_use_verified") is True
        and dataset.get("data_rights_verified_for_training") is True
        and str(rights.get("evidence_reference") or "").strip()
    )
    actions_verified = bool(
        dataset.get("corporate_action_coverage_complete") is True
        and action_coverage.get("coverage_complete") is True
    )
    blockers = []
    if not rights_verified:
        blockers.append(
            "Written, source-specific NSE ML-training and validation permission "
            "covering the complete panel window is missing or unverified."
        )
    if not actions_verified:
        blockers.append(
            "A complete, rights-matched corporate-action export covering the "
            "complete panel window is missing or unverified."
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
        "trainingRightsIndependentlyVerified": rights_verified,
        "corporateActionCoverageComplete": actions_verified,
        "trainingAdmissionReady": not blockers,
        "trainingBlockers": blockers,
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
            "model": "Athena Research Challenger Tournament",
            "modelVersion": "research-intraday-0.2-tournament",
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

    if not readiness_audit.get("trainingAdmissionReady", False):
        blockers = readiness_audit.get("trainingBlockers", [])
        return _json_value({
            "schemaVersion": 1,
            "model": "Athena Research Challenger Tournament",
            "modelVersion": "research-intraday-0.3-rights-gated",
            "status": "training_blocked",
            "predictionStatus": "training_admission_blocked",
            "researchOnly": True,
            "modelTrained": False,
            "probabilitiesCalibratedForResearch": False,
            "productionRelease": False,
            "productionGateChanged": False,
            "asOf": as_of,
            "forecastDate": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            "targetSession": target_meta.get("targetSession"),
            "runSlot": run_slot,
            "generatedAt": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(),
            "predictionScope": "Next NSE session open-to-close return.",
            "sourceAudit": source_audit,
            "training": {
                "status": "blocked_before_fit",
                "trainingStarted": False,
                "rows": 0,
                "sessions": 0,
                "blockers": blockers,
                "trainingRightsStatus": (
                    "verified" if readiness_audit.get("trainingRightsIndependentlyVerified")
                    else "not_verified"
                ),
                "corporateActionCoverageComplete": readiness_audit.get(
                    "corporateActionCoverageComplete", False
                ),
            },
            "validation": {"status": "not_run"},
            "universe": {
                "currentCandidatesScored": 0,
                "liquidCandidates": 0,
                "topFiveCount": 0,
            },
            "candidates": [],
            "message": (
                "Training blocked before model fitting. No numerical predictions "
                "or probabilities were generated because mandatory data-rights "
                "and/or corporate-action evidence is incomplete."
            ),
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
    # Fit only after a challenger has beaten the locked baseline in both the
    # selection period and the untouched final holdout. Otherwise publish NO EDGE.
    final_train = historical.copy()
    if final_train["DATE"].max() >= latest_timestamp:
        final_train = final_train.loc[final_train["DATE"] < latest_timestamp].copy()
    final_train = add_top20_labels(final_train)
    if final_train["DATE"].nunique() < 150:
        raise ValueError("Final model has fewer than 150 matured training sessions")

    if not validation.get("championValidated", False):
        evaluated = validation.get("status") == "evaluated"
        return _json_value({
            "schemaVersion": 1,
            "model": "Athena Research Challenger Tournament",
            "modelVersion": "research-intraday-0.2-tournament",
            "status": "no_edge" if evaluated else "validation_incomplete",
            "predictionStatus": "no_validated_edge" if evaluated else "validation_incomplete",
            "researchOnly": True,
            "modelTrained": False,
            "challengerModelsTrained": evaluated,
            "championModel": None,
            "probabilitiesCalibratedForResearch": False,
            "productionRelease": False,
            "productionGateChanged": False,
            "asOf": as_of,
            "forecastDate": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            "targetSession": target_meta.get("targetSession"),
            "runSlot": run_slot,
            "generatedAt": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(),
            "predictionScope": "Next NSE session open-to-close return.",
            "sourceAudit": source_audit,
            "training": {
                "status": "challengers_evaluated_no_final_model",
                "rows": int(len(final_train)),
                "sessions": int(final_train["DATE"].nunique()),
                "featureCount": len(FEATURES),
                "features": FEATURES,
                "label": "next NSE session intraday close/open - 1",
                "labelsMaturedThrough": as_of,
                "challengerModels": ["hist_gradient_boosting", "extra_trees", "ridge"],
                "usesHistoricalAMFICategories": False,
                "usesCorporateActionAdjustedClose": False,
                "trainingRightsStatus": "not verified by this experimental model; production rights gate remains unchanged",
            },
            "validation": validation,
            "universe": {
                "trainingUniverse": "Liquid NSE main-board EQ securities; no retrospective AMFI membership join.",
                "candidateUniverse": "Current-session AMFI-labelled Small/Mid-cap main-board EQ discovery sidecar.",
                "currentCandidatesScored": 0,
                "liquidCandidates": 0,
                "topFiveCount": 0,
            },
            "candidates": [],
            "message": (
                "NO EDGE: no challenger beat the strongest simple momentum baseline "
                "in both model-selection folds and the untouched final holdout. "
                "Athena intentionally withheld numerical stock predictions."
                if evaluated else
                "Walk-forward validation was incomplete. Athena withheld numerical stock predictions."
            ),
        })

    # Refit all challengers on the full matured history, then use only the
    # preselected and independently validated champion for current inference.
    regressor, classifier = fit_pair(final_train, seed=20261216)
    final_alternatives = fit_alternative_regressors(final_train, seed=20261216)
    final_regressors = {
        "hist_gradient_boosting": regressor,
        **final_alternatives,
    }
    champion_name = validation["championModel"]
    regressor = final_regressors[champion_name]

    scored, candidate_meta = _current_candidates(features, sidecar_path, as_of)
    if not scored.empty:
        scored = scored.loc[scored["MODEL_FEATURE_GATE"]].copy()
    if scored.empty:
        return _json_value({
            "schemaVersion": 1,
            "model": "Athena Research Challenger Tournament · " + champion_name,
            "modelVersion": "research-intraday-0.2-tournament",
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
    probability_valid = (
        champion_name == "hist_gradient_boosting"
        and validation.get("championValidated") is True
        and calibrator is not None
        and validation.get("top20BrierSkill") is not None
        and float(validation["top20BrierSkill"]) > 0
        and validation.get("histGradientClassifierTop20Auc") is not None
        and float(validation["histGradientClassifierTop20Auc"]) > 0.52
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
    for rank, row in enumerate(top.to_dict("records"), start=1):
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
        "model": "Athena Research Challenger Tournament · " + champion_name,
        "modelVersion": "research-intraday-0.2-tournament",
        "status": "research_predictions_available" if forecast_available else target_meta["status"],
        "predictionStatus": "experimental_research_only",
        "researchOnly": True,
        "modelTrained": True,
        "probabilitiesCalibratedForResearch": bool(probability_valid),
        "championModel": champion_name,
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
            "selectedChallenger": champion_name,
            "regressor": "Preselected challenger refit on all matured history, clipped to the final training-label 1st/99th percentiles",
            "predictionClipBoundsPct": [
                round(float(prediction_lower) * 100.0, 3),
                round(float(prediction_upper) * 100.0, 3),
            ],
            "top20Classifier": "HistGradientBoostingClassifier",
            "probabilityCalibration": "Platt logistic calibration using earlier out-of-sample folds; probabilities withheld unless final chronological holdout shows positive Brier skill and positive ranking evidence.",
            "temporalPolicy": "Three chronological folds with a one-session label-maturity embargo; final fold is untouched by the calibrator.",
            "sampling": f"Maximum {MAX_ROWS_PER_SESSION} training rows per exchange session, deterministic random seed.",
        },
        "limitations": [
            "Challenger selection uses folds 1-2 only; fold 3 is an untouched acceptance holdout. No fallback challenger is chosen after inspecting that holdout.",
            "NO EDGE is published when no challenger beats the locked momentum baseline with positive mean Top-5 return and positive daily rank IC in both periods.",
            "Experimental research output only; not an investment recommendation or execution instruction.",
            "Daily Bhavcopy does not contain bid/ask spread, depth, queue position, market impact or live price-band status.",
            "Intraday target is measured from the next session's opening price; no pre-open entry or predicted closing price is invented.",
            "The experimental model does not certify data-use permissions. The separate production model and its rights, corporate-action and point-in-time gates remain unchanged.",
            "Current Small/Mid-cap classification is used only for today's candidate filter; historical training is broad liquid EQ and does not claim historical market-cap membership.",
        ],
        "candidates": predictions if forecast_available else [],
        "message": (
            "Experimental model forecast built from the latest verified NSE session."
            if forecast_available else target_meta.get("message", "No forecast window is available.")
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
        "training_sessions": report["training"].get("sessions", 0),
        "validation": report["validation"],
        "candidate_count": len(report["candidates"]),
        "probabilities_calibrated_for_research": report["probabilitiesCalibratedForResearch"],
        "paths": paths,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
