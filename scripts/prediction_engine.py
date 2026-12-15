"""Prediction-first, point-in-time ranking and walk-forward evaluation.

This module deliberately separates discovery scores from probabilities. It
creates next-session extreme-gainer labels only inside a date-specific,
verified AMFI Small/Mid-cap main-board EQ universe. It benchmarks simple
signals before any fitted model is permitted to graduate.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
import pandas as pd

KEYS = ["DATE", "SYMBOL", "SERIES"]
FEATURES = ("RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20", "BREAK20")
REQUIRED = set(KEYS + ["FWD1", "MARKET_CAP_CLASS", "ASSET_CLASS"])


@dataclass(frozen=True)
class GateResult:
    ready: bool
    reasons: tuple[str, ...]


def eligible_point_in_time(frame: pd.DataFrame) -> pd.DataFrame:
    """Fail closed: only verified, date-specific AMFI Small/Mid main-board EQ."""
    missing = {"DATE", "SYMBOL", "SERIES", "MARKET_CAP_CLASS", "ASSET_CLASS"} - set(frame.columns)
    if missing:
        raise ValueError("Missing point-in-time universe fields: " + ", ".join(sorted(missing)))
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    if out["DATE"].isna().any():
        raise ValueError("Invalid DATE in point-in-time universe")
    category = out["MARKET_CAP_CLASS"].astype("string").str.strip().str.title()
    asset = out["ASSET_CLASS"].astype("string").str.strip()
    series = out["SERIES"].astype("string").str.strip().str.upper()
    mask = category.isin(["Small Cap", "Mid Cap"]) & asset.eq("Equity") & series.eq("EQ")
    return out.loc[mask].copy()


def add_extreme_gainer_targets(frame: pd.DataFrame) -> pd.DataFrame:
    """Label next-session Top-10/20/Top-1% and return thresholds per forecast date."""
    missing = REQUIRED - set(frame.columns)
    if missing:
        raise ValueError("Missing target inputs: " + ", ".join(sorted(missing)))
    out = eligible_point_in_time(frame)
    out["FWD1"] = pd.to_numeric(out["FWD1"], errors="coerce")
    out["TOP10"] = False
    out["TOP20"] = False
    out["TOP1PCT"] = False
    out["GT3"] = out["FWD1"].gt(0.03)
    out["GT5"] = out["FWD1"].gt(0.05)
    out["POSITIVE"] = out["FWD1"].gt(0)
    for _, idx in out.groupby("DATE", sort=True).groups.items():
        valid = out.loc[idx].dropna(subset=["FWD1"]).sort_values(
            ["FWD1", "SYMBOL"], ascending=[False, True], kind="mergesort"
        )
        n = len(valid)
        if not n:
            continue
        top10 = valid.head(min(10, n)).index
        top20 = valid.head(min(20, n)).index
        top1 = valid.head(max(1, int(np.ceil(n * 0.01)))).index
        out.loc[top10, "TOP10"] = True
        out.loc[top20, "TOP20"] = True
        out.loc[top1, "TOP1PCT"] = True
    return out


def baseline_scores(frame: pd.DataFrame) -> dict[str, pd.Series]:
    """Produce independent, transparent ranking baselines; no fitted probabilities."""
    def col(name):
        if name not in frame:
            return pd.Series(np.nan, index=frame.index, dtype=float)
        return pd.to_numeric(frame[name], errors="coerce")
    return {
        "previous_session_momentum": col("RET1"),
        "three_to_five_session_momentum": col("RET5"),
        "turnover_surprise": np.log1p(col("REL_TURN20").clip(lower=0)),
        "volume_surprise": np.log1p(col("REL_VOL20").clip(lower=0)),
        "breakout_only": col("BREAK20"),
        "simple_momentum_volume": col("RET1").rank(pct=True) * 0.5
            + np.log1p(col("REL_VOL20").clip(lower=0)).rank(pct=True) * 0.5,
    }


def _ndcg(actual: np.ndarray, predicted_order: np.ndarray, k: int) -> float:
    gains = np.asarray(actual[predicted_order[:k]], dtype=float)
    discounts = 1.0 / np.log2(np.arange(2, len(gains) + 2))
    dcg = float(np.sum(gains * discounts))
    ideal = np.sort(np.asarray(actual, dtype=float))[::-1][:k]
    idcg = float(np.sum(ideal / np.log2(np.arange(2, len(ideal) + 2))))
    return dcg / idcg if idcg > 0 else 0.0


def evaluate_rankings(frame: pd.DataFrame, score_map: dict[str, pd.Series],
                      ks: Iterable[int] = (10, 20)) -> dict:
    """Evaluate daily cross-sectional ranks against realized next-session labels."""
    labelled = add_extreme_gainer_targets(frame)
    daily = {}
    metric_names = [metric for k in ks for metric in
                    (f"precision@{k}", f"recall@{k}", f"ndcg@{k}",
                     f"top1pct_capture@{k}", f"positive_hit_rate@{k}",
                     f"gt3_hit_rate@{k}", f"gt5_hit_rate@{k}")]
    aggregate = {name: {metric: [] for metric in metric_names} for name in score_map}
    for date, day in labelled.groupby("DATE", sort=True):
        day_scores = {}
        actual = day["FWD1"].to_numpy(dtype=float)
        valid = np.isfinite(actual)
        day = day.loc[valid]
        if day.empty:
            continue
        actual = day["FWD1"].to_numpy(dtype=float)
        day_results = {}
        for name, scores in score_map.items():
            s = pd.to_numeric(scores.reindex(day.index), errors="coerce")
            # Missing predictors rank last; stable symbol tie-break makes results reproducible.
            order_frame = pd.DataFrame({"score": s, "symbol": day["SYMBOL"].astype(str)}, index=day.index)
            order = order_frame.sort_values(["score", "symbol"], ascending=[False, True],
                                            na_position="last", kind="mergesort").index
            positions = day.index.get_indexer(order)
            metrics = {}
            for k in ks:
                kk = min(int(k), len(day))
                truth = day["TOP10" if k == 10 else "TOP20" if k == 20 else "TOP20"].to_numpy(dtype=bool)
                hits = int(truth[positions[:kk]].sum())
                total = int(truth.sum())
                precision = hits / kk if kk else 0.0
                recall = hits / total if total else 0.0
                # NDCG uses the actual next-session percentage return as nonnegative gain.
                gains = np.maximum(actual, 0.0)
                metrics[f"precision@{k}"] = precision
                metrics[f"recall@{k}"] = recall
                selected = day.iloc[positions[:kk]]
                top1_truth = selected["TOP1PCT"].to_numpy(dtype=bool)
                top1_total = int(day["TOP1PCT"].sum())
                metrics[f"ndcg@{k}"] = _ndcg(gains, positions, kk)
                metrics[f"top1pct_capture@{k}"] = int(top1_truth.sum()) / top1_total if top1_total else 0.0
                metrics[f"positive_hit_rate@{k}"] = float(selected["POSITIVE"].mean())
                metrics[f"gt3_hit_rate@{k}"] = float(selected["GT3"].mean())
                metrics[f"gt5_hit_rate@{k}"] = float(selected["GT5"].mean())
                for metric in metric_names:
                    if metric in metrics:
                        aggregate[name][metric].append(metrics[metric])
            day_results[name] = metrics
        daily[str(pd.Timestamp(date).date())] = day_results
    summary = {
        name: {metric: (float(np.mean(values)) if values else None)
               for metric, values in metrics.items()}
        for name, metrics in aggregate.items()
    }
    return {"sessions": len(daily), "summary": summary, "daily": daily,
            "target_definition": "Cross-sectional next exchange-session FWD1 ranks within verified AMFI Small/Mid main-board EQ only."}


def release_gate(*, point_in_time_snapshots_audited: bool, corporate_actions_adjusted: bool,
                 out_of_sample_sessions: int, beats_best_baseline: bool,
                 locked_holdout_passed: bool, data_rights_verified: bool = False,
                 probability_calibration_passed: bool = False) -> GateResult:
    """Forecast release gate. Written data rights and calibration are independent controls."""
    reasons = []
    if not data_rights_verified:
        reasons.append("Written data-use authorisation is not verified for every model input")
    if not point_in_time_snapshots_audited:
        reasons.append("Point-in-time AMFI constituent snapshots are not audited")
    if not corporate_actions_adjusted:
        reasons.append("Corporate-action-adjusted return labels are not verified")
    if out_of_sample_sessions < 60:
        reasons.append("Fewer than 60 chronological out-of-sample sessions")
    if not beats_best_baseline:
        reasons.append("No demonstrated improvement over the strongest simple baseline")
    if not locked_holdout_passed:
        reasons.append("Locked chronological holdout has not passed")
    return GateResult(ready=not reasons, reasons=tuple(reasons))


def probability_release_allowed(
    calibration_passed: bool,
    holdout_passed: bool,
    data_rights_verified: bool = False,
) -> bool:
    """Never infer probability from rank score or model confidence or unlicensed inputs."""
    return bool(calibration_passed and holdout_passed and data_rights_verified)
