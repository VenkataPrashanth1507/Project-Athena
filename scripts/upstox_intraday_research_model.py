"""Upstox-only split-invariant intraday research ranker.

Only same-session features and the next session's open-to-close return are
used. It intentionally emits ranks, not probabilities or price/return targets.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

IDENTITY = ["DATE", "SYMBOL", "SERIES", "ISIN"]
FEATURES = [
    "INTRADAY_RET1", "INTRADAY_RET3", "INTRADAY_RET5", "INTRADAY_VOL20",
    "RANGE_PCT", "RANGE_MEAN20", "CLOSE_LOCATION", "REL_TURN20",
    "TURNOVER_MOM5", "TURNOVER_VOL20",
]
TARGET = "FWD1_OPEN_TO_CLOSE"
RIGHTS_EVIDENCE = "https://upstox.com/developer/api-documentation/api-usage-policy/"
MIN_FEATURE_COVERAGE = 0.70


@dataclass(frozen=True)
class ResearchPolicy:
    min_train_sessions: int = 120
    min_test_sessions: int = 20
    embargo_sessions: int = 2
    max_train_sessions: int = 500
    max_folds: int = 6
    top_k: int = 5
    max_fit_rows: int = 100000
    random_state: int = 42

    def __post_init__(self):
        if self.min_train_sessions < 20 or self.min_test_sessions < 1 or self.embargo_sessions < 1:
            raise ValueError("Invalid chronological research policy")
        if self.max_folds < 1 or self.top_k != 5 or self.max_fit_rows < 1000:
            raise ValueError("Invalid research ranker configuration")


def _bools(values: pd.Series) -> pd.Series:
    return values.astype("string").str.strip().str.lower().isin({"true", "1", "yes", "y"})


def validate_panel(panel: pd.DataFrame) -> pd.DataFrame:
    required = set(IDENTITY + [
        "PIT_ELIGIBLE", "PIT_MAPPING_STATUS", "MARKET_CAP_CLASS", "ASSET_CLASS",
        "DATA_PROVIDER", "DATA_RIGHTS_VERIFIED", "DATA_RIGHTS_EVIDENCE",
        "DATA_RIGHTS_SCOPE", TARGET, *FEATURES,
    ])
    missing = required - set(panel.columns)
    if missing:
        raise ValueError("Missing Upstox intraday panel fields: " + ", ".join(sorted(missing)))
    out = panel.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    if out["DATE"].isna().any():
        raise ValueError("Invalid date in Upstox intraday panel")
    for column in ("SYMBOL", "SERIES", "ISIN", "PIT_MAPPING_STATUS", "MARKET_CAP_CLASS", "ASSET_CLASS", "DATA_PROVIDER"):
        out[column] = out[column].astype("string").str.strip()
    out["SYMBOL"] = out["SYMBOL"].str.upper()
    out["SERIES"] = out["SERIES"].str.upper()
    out["ISIN"] = out["ISIN"].str.upper()
    out["DATA_PROVIDER"] = out["DATA_PROVIDER"].str.upper()
    if out.duplicated(IDENTITY).any():
        raise ValueError("Duplicate DATE/SYMBOL/SERIES/ISIN rows")
    isin_ok = out["ISIN"].str.fullmatch(r"INE[A-Z0-9]{9}", na=False)
    eligible = (
        out["SYMBOL"].notna() & out["SYMBOL"].str.len().gt(0)
        & out["SERIES"].eq("EQ")
        & isin_ok
        & _bools(out["PIT_ELIGIBLE"])
        & out["PIT_MAPPING_STATUS"].eq("verified_small_mid_eq")
        & out["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap"])
        & out["ASSET_CLASS"].eq("Equity")
        & out["DATA_PROVIDER"].eq("UPSTOX_HISTORICAL_CANDLE_V3")
        & _bools(out["DATA_RIGHTS_VERIFIED"])
        & out["DATA_RIGHTS_EVIDENCE"].astype("string").str.strip().eq(RIGHTS_EVIDENCE)
        & out["DATA_RIGHTS_SCOPE"].astype("string").str.lower().str.contains(
            "private individual research only", regex=False, na=False
        )
    )
    out = out.loc[eligible].copy()
    for column in FEATURES + [TARGET]:
        out[column] = pd.to_numeric(out[column], errors="coerce").replace([np.inf, -np.inf], np.nan)
    coverage = out[FEATURES].notna().sum(axis=1) / float(len(FEATURES))
    out = out.loc[coverage >= MIN_FEATURE_COVERAGE].copy()
    return out.sort_values(["DATE", "ISIN"]).reset_index(drop=True)


def _models(seed: int):
    return {
        "ridge": make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=8.0)),
        "extra_trees": make_pipeline(SimpleImputer(strategy="median"), ExtraTreesRegressor(
            n_estimators=60, min_samples_leaf=8, max_features=0.8,
            n_jobs=-1, random_state=seed,
        )),
        "random_forest": make_pipeline(SimpleImputer(strategy="median"), RandomForestRegressor(
            n_estimators=60, min_samples_leaf=8, max_features=0.8,
            n_jobs=-1, random_state=seed,
        )),
        "hist_gradient_boosting": make_pipeline(SimpleImputer(strategy="median"), HistGradientBoostingRegressor(
            max_iter=70, learning_rate=0.05, max_leaf_nodes=15,
            l2_regularization=2.0, random_state=seed,
        )),
    }


def _cross_sectional_scores(models, frame: pd.DataFrame) -> pd.Series:
    ranked = []
    for model in models:
        prediction = pd.Series(model.predict(frame[FEATURES]), index=frame.index)
        ranked.append(prediction.rank(method="average", pct=True))
    return pd.concat(ranked, axis=1).mean(axis=1)


def _metric_for_day(day: pd.DataFrame, scores: pd.Series, k: int) -> dict[str, float | int | None]:
    actual = pd.to_numeric(day[TARGET], errors="coerce")
    valid = actual.notna() & scores.reindex(day.index).notna()
    sample = day.loc[valid].copy()
    if sample.empty:
        return {"n": 0, "top5_mean_return_pct": None, "top5_hit_rate_pct": None, "top5_recall": None}
    sample["_score"] = scores.reindex(sample.index)
    k = min(k, len(sample))
    chosen = sample.nlargest(k, "_score")
    best = set(sample.nlargest(k, TARGET).index)
    rank_ic = sample["_score"].corr(sample[TARGET], method="spearman")
    return {
        "n": int(len(sample)),
        "top5_mean_return_pct": float(chosen[TARGET].mean() * 100),
        "top5_hit_rate_pct": float((chosen[TARGET] > 0).mean() * 100),
        "top5_recall": float(len(best.intersection(chosen.index)) / k),
        "rank_ic": None if pd.isna(rank_ic) else float(rank_ic),
    }


def _bounded_train(train: pd.DataFrame, policy: ResearchPolicy) -> pd.DataFrame:
    if len(train) <= policy.max_fit_rows:
        return train
    return train.sample(n=policy.max_fit_rows, random_state=policy.random_state).sort_index()


def walk_forward_validate(panel: pd.DataFrame, policy: ResearchPolicy = ResearchPolicy()) -> dict[str, Any]:
    data = validate_panel(panel)
    dates = sorted(data["DATE"].unique())
    required = policy.min_train_sessions + policy.embargo_sessions + policy.min_test_sessions
    if len(dates) < required:
        return {"status": "blocked_insufficient_history", "sessions": len(dates), "required_sessions": required, "test_sessions": 0}
    starts = list(range(policy.min_train_sessions + policy.embargo_sessions, len(dates), policy.min_test_sessions))
    if len(starts) > policy.max_folds:
        selected = np.linspace(0, len(starts) - 1, policy.max_folds, dtype=int)
        starts = [starts[int(i)] for i in selected]
    folds = []
    for start in starts:
        train_end = start - policy.embargo_sessions
        train_start = max(0, train_end - policy.max_train_sessions)
        train_dates = dates[train_start:train_end]
        test_dates = dates[start:start + policy.min_test_sessions]
        train = data.loc[data.DATE.isin(train_dates)].dropna(subset=[TARGET])
        test = data.loc[data.DATE.isin(test_dates)]
        if train.DATE.nunique() < policy.min_train_sessions or test.empty:
            continue
        train = _bounded_train(train, policy)
        models = list(_models(policy.random_state).values())
        for model in models:
            model.fit(train[FEATURES], train[TARGET])
        scores = _cross_sectional_scores(models, test)
        baseline = test["INTRADAY_RET5"].rank(method="average", pct=True)
        for session, day in test.groupby("DATE", sort=True):
            score = scores.loc[day.index]
            baseline_score = baseline.loc[day.index]
            folds.append({
                "date": str(pd.Timestamp(session).date()),
                "model": _metric_for_day(day, score, policy.top_k),
                "baseline": _metric_for_day(day, baseline_score, policy.top_k),
                "train_sessions": int(train.DATE.nunique()),
                "train_rows": int(len(train)),
            })
    valid = [row for row in folds if row["model"]["n"]]
    if not valid:
        return {"status": "blocked_no_valid_folds", "sessions": len(dates), "test_sessions": 0}
    def mean(field, side="model"):
        values = [row[side].get(field) for row in valid if row[side].get(field) is not None]
        return float(np.mean(values)) if values else None
    model_mean = mean("top5_mean_return_pct")
    baseline_mean = mean("top5_mean_return_pct", "baseline")
    model_recall = mean("top5_recall")
    baseline_recall = mean("top5_recall", "baseline")
    return {
        "status": "evaluated",
        "sessions": int(len(dates)),
        "test_sessions": int(len(valid)),
        "folds": int(len({row["date"] for row in valid})),
        "train_window_max_sessions": policy.max_train_sessions,
        "embargo_sessions": policy.embargo_sessions,
        "top_k": policy.top_k,
        "target": "next-session open-to-close return, calculated within that session",
        "ensemble": {
            "top5_mean_realised_return_pct": model_mean,
            "top5_positive_hit_rate_pct": mean("top5_hit_rate_pct"),
            "top5_recall_of_actual_best_five": model_recall,
            "mean_rank_ic": mean("rank_ic"),
        },
        "momentum_baseline": {
            "top5_mean_realised_return_pct": baseline_mean,
            "top5_positive_hit_rate_pct": mean("top5_hit_rate_pct", "baseline"),
            "top5_recall_of_actual_best_five": baseline_recall,
        },
        "beats_momentum_baseline_mean_return": bool(
            model_mean is not None and baseline_mean is not None and model_mean > baseline_mean
        ),
        "beats_momentum_baseline_top5_recall": bool(
            model_recall is not None and baseline_recall is not None and model_recall > baseline_recall
        ),
        "daily_out_of_sample": folds,
        "validation_scope": "chronological walk-forward with embargo; same-session open-to-close outcomes",
        "cost_basis": "gross; fees, taxes, spread, slippage and market impact are not deducted",
    }


def fit_latest_ranker(panel: pd.DataFrame, policy: ResearchPolicy = ResearchPolicy()) -> dict[str, Any]:
    data = validate_panel(panel)
    dates = sorted(data.DATE.unique())
    required = policy.min_train_sessions + policy.embargo_sessions
    if len(dates) < required:
        return {"status": "blocked_insufficient_history", "candidates": []}
    latest = dates[-1]
    train_dates = dates[max(0, len(dates) - policy.embargo_sessions - policy.max_train_sessions):-policy.embargo_sessions]
    train = data.loc[data.DATE.isin(train_dates)].dropna(subset=[TARGET])
    current = data.loc[data.DATE.eq(latest)].copy()
    if train.DATE.nunique() < policy.min_train_sessions or current.empty:
        return {"status": "blocked_no_train_or_latest_cross_section", "candidates": []}
    train = _bounded_train(train, policy)
    models = list(_models(policy.random_state).values())
    for model in models:
        model.fit(train[FEATURES], train[TARGET])
    current["RANK_SCORE"] = _cross_sectional_scores(models, current)
    current["RANK"] = current["RANK_SCORE"].rank(ascending=False, method="first").astype(int)
    chosen = current.sort_values(["RANK", "SYMBOL"]).head(policy.top_k)
    candidates = [{
        "rank": int(row.RANK),
        "symbol": str(row.SYMBOL),
        "marketCapClass": str(row.MARKET_CAP_CLASS),
        "rankScore": round(float(row.RANK_SCORE) * 100, 2),
    } for row in chosen.itertuples()]
    return {
        "status": "research_rank_only" if len(candidates) == policy.top_k else "blocked_short_cross_section",
        "forecast_date": str(pd.Timestamp(latest).date()),
        "training_sessions": int(train.DATE.nunique()),
        "training_rows": int(len(train)),
        "candidate_count": int(len(candidates)),
        "candidates": candidates,
        "probabilities": None,
        "predicted_returns": None,
    }
