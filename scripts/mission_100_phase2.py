#!/usr/bin/env python3
"""Mission 100 Phase 2: full-universe, point-in-time discovery evaluation.

Uses verified NSE normalized Parquet and archived AMFI half-year snapshots.
Outputs descriptive research metrics only. Raw bhavcopy close prices are not
corporate-action adjusted; this report must not authorise forecast release.
"""
from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from dashboard_metrics import add_market_session_features
from prediction_engine_v3 import add_prediction_features, rank_precision_first, rank_v3

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "reports" / "mission_100_phase2"
KS = (3, 5, 10, 20)
MIN_UNIVERSE = 25
METHODS = (
    "mission_100_precision_first",
    "athena_3_v3",
    "athena_2_radar",
    "previous_session_momentum",
    "five_session_momentum",
    "twenty_session_momentum",
    "relative_volume",
    "relative_turnover",
    "breakout_only",
)


def load_amfi_snapshots():
    folder = DATA / "amfi_history"
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        raise RuntimeError("AMFI point-in-time manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    snapshots = []
    for item in manifest.get("snapshots", []):
        path = folder / (str(item["snapshot_id"]) + ".json")
        if not path.exists():
            raise RuntimeError("AMFI snapshot file missing: " + path.name)
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("snapshot_id") != item.get("snapshot_id"):
            raise ValueError("AMFI snapshot ID mismatch: " + path.name)
        if int(payload.get("row_count", -1)) != len(payload.get("rows", [])):
            raise ValueError("AMFI snapshot row-count mismatch: " + path.name)
        if int(item.get("row_count", -1)) != int(payload.get("row_count", -2)):
            raise ValueError("AMFI manifest/snapshot row-count mismatch: " + path.name)
        mapping = {}
        ambiguous = set()
        for row in payload.get("rows", []):
            symbol = str(row.get("nse_symbol") or "").strip().upper()
            isin = str(row.get("isin") or "").strip().upper()
            category = str(row.get("category") or "").strip().title()
            if not symbol or category not in {"Small Cap", "Mid Cap", "Large Cap"}:
                continue
            previous = mapping.get(symbol)
            if previous and previous["isin"] != isin:
                ambiguous.add(symbol)
            else:
                mapping[symbol] = {"category": category, "isin": isin}
        for symbol in ambiguous:
            mapping.pop(symbol, None)
        snapshots.append({
            "id": payload["snapshot_id"],
            "valid_from": pd.Timestamp(payload["valid_from_conservative"]),
            "valid_to": pd.Timestamp(payload["valid_to"]),
            "mapping": mapping,
            "ambiguous_symbols": len(ambiguous),
            "rows": int(payload.get("row_count", len(payload.get("rows", [])))),
        })
    snapshots.sort(key=lambda x: x["valid_from"])
    if not snapshots:
        raise RuntimeError("No AMFI snapshots available")
    return snapshots, manifest


def load_market_panel():
    paths = sorted((DATA / "normalized").glob("sec_bhavdata_full_*.parquet"))
    if not paths:
        raise RuntimeError("No normalized NSE Parquet partitions found")
    frames = [pd.read_parquet(path) for path in paths]
    frame = pd.concat(frames, ignore_index=True, sort=False)
    frame.columns = [str(c).strip().upper() for c in frame.columns]
    required = {
        "SYMBOL", "SERIES", "EXCHANGE_DATE", "PREV_CLOSE", "HIGH_PRICE",
        "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS",
    }
    missing = required - set(frame.columns)
    if missing:
        raise RuntimeError("Normalized NSE data missing: " + ", ".join(sorted(missing)))
    numeric = [
        "PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE",
        "TTL_TRD_QNTY", "TURNOVER_LACS", "DELIV_PER",
    ]
    for col in numeric:
        if col in frame:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["SYMBOL"] = frame["SYMBOL"].astype(str).str.strip().str.upper()
    frame["SERIES"] = frame["SERIES"].astype(str).str.strip().str.upper()
    frame["DATE"] = pd.to_datetime(frame["EXCHANGE_DATE"], errors="coerce").dt.normalize()
    frame = frame.dropna(subset=["DATE", "SYMBOL", "SERIES"])
    if frame.duplicated(["DATE", "SYMBOL", "SERIES"]).any():
        raise ValueError("Duplicate date/symbol/series rows in normalized NSE history")
    frame["TURNOVER_CR"] = frame["TURNOVER_LACS"] / 100.0
    frame = add_market_session_features(frame)
    frame = add_athena2_radar_score(frame)
    return frame, paths


def add_athena2_radar_score(frame):
    """Reproduce the dashboard's legacy Radar score for a fair control."""
    out = frame.copy()
    equity_mask = out["ASSET_CLASS"].astype(str).str.startswith("Equity")
    out["RANK_RET1"] = np.nan
    out["RANK_RET5"] = np.nan
    equity_daily = out.loc[equity_mask].groupby("DATE", sort=False, observed=True)
    out.loc[equity_mask, "RANK_RET1"] = equity_daily["RET1"].rank(pct=True).to_numpy()
    out.loc[equity_mask, "RANK_RET5"] = equity_daily["RET5"].rank(pct=True).to_numpy()
    out["VOL_SCORE"] = (
        np.log(pd.to_numeric(out["REL_VOL20"], errors="coerce").clip(lower=0.01))
        / math.log(5)
    ).clip(0, 1)
    out["TURN_SCORE"] = (
        np.log(pd.to_numeric(out["REL_TURN20"], errors="coerce").clip(lower=0.01))
        / math.log(5)
    ).clip(0, 1)
    out["DELIV_SCORE"] = (
        (pd.to_numeric(out.get("DELIV_PREMIUM"), errors="coerce") - 0.8) / 1.0
    ).clip(0, 1)
    total = pd.Series(0.0, index=out.index)
    for column, weight in [
        ("RANK_RET1", 25), ("RANK_RET5", 20), ("VOL_SCORE", 20),
        ("BREAK20", 15), ("DELIV_SCORE", 10), ("TURN_SCORE", 10),
    ]:
        values = pd.to_numeric(out[column], errors="coerce")
        valid = values.notna()
        total.loc[valid] += values.loc[valid].clip(0, 1) * weight
    out["RADAR_SCORE"] = total
    return out


def attach_point_in_time_amfi(frame, snapshots):
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    if out["DATE"].isna().any():
        raise ValueError("Invalid dates in point-in-time AMFI join")
    out["MARKET_CAP_CLASS"] = pd.NA
    out["AMFI_SNAPSHOT_ID"] = pd.NA
    for snapshot in snapshots:
        mask = out["DATE"].between(snapshot["valid_from"], snapshot["valid_to"])
        if not mask.any():
            continue
        symbols = out.loc[mask, "SYMBOL"]
        out.loc[mask, "MARKET_CAP_CLASS"] = symbols.map(
            {symbol: row["category"] for symbol, row in snapshot["mapping"].items()}
        )
        out.loc[mask, "AMFI_SNAPSHOT_ID"] = snapshot["id"]
    # AMFI's published NSE-symbol mapping is used because historical NSE
    # security-master/ISIN crosswalks are not archived in the source dataset.
    # Ambiguous symbols are removed in each snapshot before this join.
    out["ASSET_CLASS"] = out["ASSET_CLASS"].astype(str)
    eligible = out.loc[
        out["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap"])
        & out["SERIES"].isin(["EQ", "BZ"])
        & out["ASSET_CLASS"].eq("Equity")
        & out["CLOSE_PRICE"].gt(0)
        & out["TTL_TRD_QNTY"].gt(0)
    ].copy()
    return eligible


def _rank_score(values):
    return pd.to_numeric(values, errors="coerce").rank(method="average", pct=True)


def score_cross_section(day):
    featured = add_prediction_features(day)
    featured["SECURITY_KEY"] = featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)
    precision = rank_precision_first(featured, min_families=2)
    evidence_lookup = precision.set_index("SECURITY_KEY")["PRECISION_EVIDENCE_FAMILIES"]
    featured["PRECISION_EVIDENCE_FAMILIES"] = (
        featured["SECURITY_KEY"].map(evidence_lookup).fillna(0).astype(int)
    )
    v3 = rank_v3(featured)
    scores = {
        "mission_100_precision_first": precision.set_index("SECURITY_KEY")["PRECISION_SCORE"],
        "athena_3_v3": v3.assign(SECURITY_KEY=v3["SYMBOL"].astype(str) + "|" + v3["SERIES"].astype(str)).set_index("SECURITY_KEY")["V3_SCORE"],
        "athena_2_radar": _rank_score(featured.assign(SECURITY_KEY=featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)).set_index("SECURITY_KEY")["RADAR_SCORE"]),
        "previous_session_momentum": _rank_score(featured.assign(SECURITY_KEY=featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)).set_index("SECURITY_KEY")["RET1"]),
        "five_session_momentum": _rank_score(featured.assign(SECURITY_KEY=featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)).set_index("SECURITY_KEY")["RET5"]),
        "twenty_session_momentum": _rank_score(featured.assign(SECURITY_KEY=featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)).set_index("SECURITY_KEY")["RET20"]),
        "relative_volume": _rank_score(featured.assign(SECURITY_KEY=featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)).set_index("SECURITY_KEY")["REL_VOL20"]),
        "relative_turnover": _rank_score(featured.assign(SECURITY_KEY=featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)).set_index("SECURITY_KEY")["REL_TURN20"]),
        "breakout_only": _rank_score(featured.assign(SECURITY_KEY=featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)).set_index("SECURITY_KEY")["BREAK20"]),
    }
    return featured, scores


def _ndcg_returns(labelled, selected, k):
    discounts = 1.0 / np.log2(np.arange(2, k + 2))
    gains = np.maximum(selected["FWD1"].to_numpy(dtype=float), 0.0)
    ideal_gains = np.sort(np.maximum(labelled["FWD1"].to_numpy(dtype=float), 0.0))[::-1][:k]
    dcg = float(np.sum(gains[:len(discounts)] * discounts[:len(gains)]))
    idcg = float(np.sum(ideal_gains * discounts[:len(ideal_gains)]))
    return dcg / idcg if idcg > 0 else None


def _daily_metrics(day, scores, k):
    # Rank the full point-in-time universe, including securities whose next
    # session outcome is unavailable. Unknown outcomes remain in the shortlist
    # denominator and are reported separately; they are never dropped before
    # candidate selection.
    universe = day.copy()
    labelled = universe.dropna(subset=["FWD1"]).copy()
    n_universe = len(universe)
    n_labelled = len(labelled)
    if n_universe == 0 or n_labelled == 0:
        return {}
    kk = min(k, n_universe)
    actual = labelled.sort_values(
        ["FWD1", "SYMBOL", "SERIES"], ascending=[False, True, True], kind="mergesort"
    )
    top10 = set(actual.head(min(10, n_labelled))["SECURITY_KEY"])
    top20 = set(actual.head(min(20, n_labelled))["SECURITY_KEY"])
    top1_n = max(1, int(math.ceil(n_labelled * 0.01)))
    top1 = set(actual.head(top1_n)["SECURITY_KEY"])
    base_gt3 = float(labelled["FWD1"].gt(0.03).mean())
    base_gt5 = float(labelled["FWD1"].gt(0.05).mean())
    base_positive = float(labelled["FWD1"].gt(0).mean())
    security_keys = universe["SYMBOL"].astype(str) + "|" + universe["SERIES"].astype(str)
    rows = {}
    selected_symbols = {}
    for method in METHODS:
        series = pd.to_numeric(scores[method].reindex(security_keys), errors="coerce")
        ranking = pd.DataFrame({
            "SYMBOL": universe["SYMBOL"].to_numpy(),
            "SERIES": universe["SERIES"].to_numpy(),
            "SECURITY_KEY": security_keys.to_numpy(),
            "score": series.to_numpy(),
            "FWD1": pd.to_numeric(universe["FWD1"], errors="coerce").to_numpy(),
        }).sort_values(["score", "SYMBOL", "SERIES"], ascending=[False, True, True],
                       na_position="last", kind="mergesort")
        selected = ranking.head(kk)
        names = set(selected["SECURITY_KEY"])
        selected_symbols[method] = names
        selected_labelled = selected.dropna(subset=["FWD1"])
        returns = selected_labelled["FWD1"]
        selected_label_coverage = len(selected_labelled) / kk
        hits10 = len(names & top10)
        hits20 = len(names & top20)
        hits1 = len(names & top1)
        hit3 = int(returns.gt(0.03).sum())
        hit5 = int(returns.gt(0.05).sum())
        positive = int(returns.gt(0).sum())
        ideal_n = min(10, n_labelled)
        rows[method] = {
            "universe_n": n_universe, "labelled_universe_n": n_labelled,
            "label_coverage_universe": n_labelled / n_universe,
            "k": kk, "selected_label_coverage": selected_label_coverage,
            "unlabelled_selected": int(kk - len(selected_labelled)),
            "top10_hits": hits10, "top10_precision": hits10 / kk,
            "top10_recall": hits10 / ideal_n,
            "top20_hits": hits20, "top20_precision": hits20 / kk,
            "top20_recall": hits20 / min(20, n_labelled),
            "top1pct_hits": hits1, "top1pct_capture": hits1 / top1_n,
            "top1pct_precision": hits1 / kk,
            "top1pct_lift": (hits1 / kk) / (top1_n / n_labelled),
            "ndcg_returns": _ndcg_returns(
                labelled,
                selected_labelled.assign(FWD1=selected_labelled["FWD1"]),
                min(kk, len(selected_labelled)),
            ) if len(selected_labelled) else None,
            "gt3_hits": hit3, "gt3_hit_rate": hit3 / kk,
            "gt3_lift": (hit3 / kk / base_gt3) if base_gt3 else None,
            "gt5_hits": hit5, "gt5_hit_rate": hit5 / kk,
            "gt5_lift": (hit5 / kk / base_gt5) if base_gt5 else None,
            "positive_hit_rate": positive / kk,
            "positive_lift": (positive / kk / base_positive) if base_positive else None,
            "base_gt3_count": int(labelled["FWD1"].gt(0.03).sum()),
            "base_gt5_count": int(labelled["FWD1"].gt(0.05).sum()),
            "base_positive_count": int(labelled["FWD1"].gt(0).sum()),
            "top1pct_n": top1_n, "actual_top10_n": len(top10), "actual_top20_n": len(top20),
            "selected_mean_return_pct": float(returns.mean() * 100) if len(returns) else None,
            "selected_median_return_pct": float(returns.median() * 100) if len(returns) else None,
        }

    actual_top10_rows = actual.head(min(10, n_labelled))
    precision_ranking = pd.DataFrame({
        "SECURITY_KEY": security_keys.to_numpy(),
        "precision_score": pd.to_numeric(
            scores["mission_100_precision_first"].reindex(security_keys),
            errors="coerce",
        ).to_numpy(),
    }).sort_values(["precision_score", "SECURITY_KEY"], ascending=[False, True],
                   na_position="last", kind="mergesort")
    precision_ranking["precision_first_rank"] = np.arange(1, len(precision_ranking) + 1)
    rank_lookup = precision_ranking.set_index("SECURITY_KEY")["precision_first_rank"].to_dict()
    score_lookup = precision_ranking.set_index("SECURITY_KEY")["precision_score"].to_dict()
    precision_top = selected_symbols["mission_100_precision_first"]
    misses = actual_top10_rows.loc[~actual_top10_rows["SECURITY_KEY"].isin(precision_top)]
    missed_rows = []
    for row in misses.itertuples():
        evidence = universe.loc[universe["SECURITY_KEY"].eq(row.SECURITY_KEY)].iloc[0]
        family_count = int(evidence.get("PRECISION_EVIDENCE_FAMILIES", 0))
        missed_rows.append({
            "date": str(pd.Timestamp(day["DATE"].iloc[0]).date()),
            "symbol": str(row.SYMBOL), "security_key": str(row.SECURITY_KEY),
            "next_session_return_pct": float(row.FWD1 * 100),
            "precision_first_rank": int(rank_lookup[row.SECURITY_KEY]),
            "precision_score": None if pd.isna(score_lookup[row.SECURITY_KEY]) else float(score_lookup[row.SECURITY_KEY]),
            "evidence_families": family_count,
            "miss_reason": "insufficient_independent_evidence" if family_count < 2 else "rank_below_fixed_shortlist",
            "market_cap_class": str(evidence["MARKET_CAP_CLASS"]),
            "series": str(row.SERIES),
            "ret1": None if pd.isna(evidence.get("RET1")) else float(evidence["RET1"] * 100),
            "ret5": None if pd.isna(evidence.get("RET5")) else float(evidence["RET5"] * 100),
            "ret20": None if pd.isna(evidence.get("RET20")) else float(evidence["RET20"] * 100),
            "relative_volume": None if pd.isna(evidence.get("REL_VOL20")) else float(evidence["REL_VOL20"]),
            "relative_turnover": None if pd.isna(evidence.get("REL_TURN20")) else float(evidence["REL_TURN20"]),
            "breakout": None if pd.isna(evidence.get("BREAK20")) else bool(evidence["BREAK20"]),
        })
    false_positives = []
    unlabelled_selected = []
    precision_selected = pd.DataFrame({
        "SECURITY_KEY": security_keys.to_numpy(),
        "score": pd.to_numeric(
            scores["mission_100_precision_first"].reindex(security_keys), errors="coerce"
        ).to_numpy(),
        "FWD1": pd.to_numeric(universe["FWD1"], errors="coerce").to_numpy(),
        "SYMBOL": universe["SYMBOL"].to_numpy(),
        "SERIES": universe["SERIES"].to_numpy(),
    }).sort_values(
        ["score", "SYMBOL", "SERIES"], ascending=[False, True, True],
        na_position="last", kind="mergesort"
    ).head(kk)
    for row in precision_selected.itertuples():
        key = row.SECURITY_KEY
        if pd.isna(row.FWD1):
            unlabelled_selected.append({
                "date": str(pd.Timestamp(day["DATE"].iloc[0]).date()),
                "symbol": str(row.SYMBOL), "security_key": key,
                "precision_first_rank": int(rank_lookup[key]),
                "status": "outcome_unavailable",
            })
        elif key not in top10:
            evidence = universe.loc[universe["SECURITY_KEY"].eq(key)].iloc[0]
            false_positives.append({
                "date": str(pd.Timestamp(day["DATE"].iloc[0]).date()),
                "symbol": str(row.SYMBOL), "security_key": key,
                "next_session_return_pct": float(row.FWD1 * 100),
                "precision_first_rank": int(rank_lookup[key]),
                "precision_score": None if pd.isna(score_lookup[key]) else float(score_lookup[key]),
                "market_cap_class": str(evidence["MARKET_CAP_CLASS"]),
                "series": str(row.SERIES),
            })
    return rows, selected_symbols, missed_rows, false_positives, unlabelled_selected, {
        "date": str(pd.Timestamp(day["DATE"].iloc[0]).date()),
        "universe_n": n_universe, "labelled_universe_n": n_labelled,
        "top1pct_n": top1_n,
        "actual_top10": sorted(top10), "actual_top20": sorted(top20),
        "actual_top1pct": sorted(top1),
    }


def evaluate(frame):
    session_results = []
    daily_records = []
    missed_records = []
    false_positive_records = []
    unlabelled_selected_records = []
    top_lists = {method: {} for method in METHODS}
    family_attribution = Counter()
    for date, day in frame.groupby("DATE", sort=True):
        day = day.copy()
        if len(day) < MIN_UNIVERSE or day["FWD1"].notna().sum() < MIN_UNIVERSE:
            continue
        featured, scores = score_cross_section(day)
        # Map back by stable symbol key; universe is unique by date/symbol/series.
        metric_by_k = {}
        selected_by_k = {}
        day_misses = []
        day_truth = None
        for k in KS:
            result = _daily_metrics(featured, scores, k)
            if not result:
                continue
            metrics, selected, misses, false_positives, unlabelled_selected, truth = result
            metric_by_k[k] = metrics
            selected_by_k[k] = selected
            day_misses.extend([{**row, "shortlist_k": k} for row in misses])
            false_positive_records.extend([{**row, "shortlist_k": k} for row in false_positives])
            unlabelled_selected_records.extend([{**row, "shortlist_k": k} for row in unlabelled_selected])
            for method, values in metrics.items():
                daily_records.append({"date": str(pd.Timestamp(date).date()), "k": k, "method": method, **values})
            day_truth = truth
        if not metric_by_k:
            continue
        median_ret1 = pd.to_numeric(day["RET1"], errors="coerce").median()
        breadth_positive = int(pd.to_numeric(day["RET1"], errors="coerce").gt(0).sum())
        breadth_negative = int(pd.to_numeric(day["RET1"], errors="coerce").lt(0).sum())
        if pd.notna(median_ret1) and median_ret1 > 0 and breadth_positive > breadth_negative:
            regime = "positive_breadth"
        elif pd.notna(median_ret1) and median_ret1 < 0 and breadth_negative > breadth_positive:
            regime = "negative_breadth"
        else:
            regime = "mixed_breadth"
        session_results.append({
            "date": str(pd.Timestamp(date).date()),
            "year": int(pd.Timestamp(date).year),
            "breadth_regime": regime,
            "metrics": metric_by_k,
        })
        for method in METHODS:
            for k, selected in selected_by_k.items():
                top_lists[method].setdefault(k, {})[str(pd.Timestamp(date).date())] = selected[method]
        missed_records.extend(day_misses)
        for method in METHODS:
            for k, selected in selected_by_k.items():
                if method != "mission_100_precision_first":
                    continue
                actual = set(day_truth["actual_top10"])
                for symbol in selected[method]:
                    row = featured.loc[(featured["SYMBOL"].astype(str) + "|" + featured["SERIES"].astype(str)).eq(symbol)].iloc[0]
                    outcome = "unlabelled" if pd.isna(row.get("FWD1")) else ("hit" if symbol in actual else "false_positive")
                    family_attribution[(outcome, "momentum")] += int(
                        pd.notna(row.get("RET1")) or pd.notna(row.get("RET5")) or pd.notna(row.get("RET20"))
                    )
                    family_attribution[(outcome, "participation")] += int(
                        pd.notna(row.get("REL_VOL20")) or pd.notna(row.get("REL_TURN20"))
                    )
                    family_attribution[(outcome, "structure")] += int(
                        pd.notna(row.get("BREAK20")) or pd.notna(row.get("CLOSE_LOCATION"))
                    )
    if not session_results:
        return {"status": "blocked_no_evaluable_sessions", "sessions": 0}

    summaries = {}
    for method in METHODS:
        summaries[method] = {}
        for k in KS:
            observations = [
                result["metrics"][k][method]
                for result in session_results if k in result["metrics"]
            ]
            if not observations:
                summaries[method][str(k)] = {"sessions": 0}
                continue
            numeric_fields = [
                key for key in observations[0]
                if key not in {"universe_n", "k"}
                and any(isinstance(row.get(key), (int, float)) and row.get(key) is not None
                        for row in observations)
            ]
            total_k = int(sum(row["k"] for row in observations))
            total_top10_hits = int(sum(row["top10_hits"] for row in observations))
            total_top20_hits = int(sum(row["top20_hits"] for row in observations))
            total_top1_hits = int(sum(row["top1pct_hits"] for row in observations))
            total_top1_truth = int(sum(row["top1pct_n"] for row in observations))
            total_gt3 = int(sum(row["gt3_hits"] for row in observations))
            total_gt5 = int(sum(row["gt5_hits"] for row in observations))
            total_positive = int(sum(round(row["positive_hit_rate"] * row["k"]) for row in observations))
            total_gt3_base = int(sum(row["base_gt3_count"] for row in observations))
            total_gt5_base = int(sum(row["base_gt5_count"] for row in observations))
            total_positive_base = int(sum(row["base_positive_count"] for row in observations))
            micro = {
                "top10_precision": total_top10_hits / total_k if total_k else None,
                "top10_recall": total_top10_hits / sum(row["actual_top10_n"] for row in observations),
                "top20_precision": total_top20_hits / total_k if total_k else None,
                "top20_recall": total_top20_hits / sum(row["actual_top20_n"] for row in observations),
                "top1pct_capture": total_top1_hits / total_top1_truth if total_top1_truth else None,
                "top1pct_precision": total_top1_hits / total_k if total_k else None,
                "top1pct_lift": (total_top1_hits / total_k) / (total_top1_truth / sum(row["labelled_universe_n"] for row in observations)) if total_top1_truth else None,
                "gt3_hit_rate": total_gt3 / total_k if total_k else None,
                "gt3_lift": (total_gt3 / total_k) / (total_gt3_base / sum(row["labelled_universe_n"] for row in observations)) if total_gt3_base else None,
                "gt5_hit_rate": total_gt5 / total_k if total_k else None,
                "gt5_lift": (total_gt5 / total_k) / (total_gt5_base / sum(row["labelled_universe_n"] for row in observations)) if total_gt5_base else None,
                "positive_hit_rate": total_positive / total_k if total_k else None,
                "positive_lift": (total_positive / total_k) / (total_positive_base / sum(row["labelled_universe_n"] for row in observations)) if total_positive_base else None,
                "selected_mean_return_pct": (
                    float(np.average(
                        [row["selected_mean_return_pct"] for row in observations
                         if row["selected_mean_return_pct"] is not None],
                        weights=[row["selected_label_coverage"] * row["k"] for row in observations
                                 if row["selected_mean_return_pct"] is not None],
                    ))
                    if any(row["selected_mean_return_pct"] is not None for row in observations)
                    else None
                ),
                "selected_median_return_pct_session_average": (
                    float(np.mean([row["selected_median_return_pct"] for row in observations
                                   if row["selected_median_return_pct"] is not None]))
                    if any(row["selected_median_return_pct"] is not None for row in observations)
                    else None
                ),
                "total_universe_observations": int(sum(row["universe_n"] for row in observations)),
                "total_labelled_observations": int(sum(row["labelled_universe_n"] for row in observations)),
                "total_selected_slots": total_k,
            }
            micro["mean_universe_n"] = float(np.mean([row["universe_n"] for row in observations]))
            micro["sessions"] = len(observations)
            summaries[method][str(k)] = {
                "session_average": {
                    field: (float(np.mean([row[field] for row in observations if row.get(field) is not None]))
                            if any(row.get(field) is not None for row in observations) else None)
                    for field in numeric_fields
                },
                "pooled": micro,
            }

    stability = {}
    for method in METHODS:
        stability[method] = {}
        for k in KS:
            by_date = top_lists[method].get(k, {})
            dates = sorted(by_date)
            overlaps = []
            for prev, current in zip(dates, dates[1:]):
                a, b = by_date[prev], by_date[current]
                union = a | b
                overlaps.append(len(a & b) / len(union) if union else 0.0)
            stability[method][str(k)] = {
                "adjacent_session_pairs": len(overlaps),
                "mean_jaccard": float(np.mean(overlaps)) if overlaps else None,
            }

    regime_performance = {}
    for regime in sorted({item["breadth_regime"] for item in session_results}):
        regime_performance[regime] = {}
        regime_sessions = [item for item in session_results if item["breadth_regime"] == regime]
        for method in METHODS:
            regime_performance[regime][method] = {}
            for k in KS:
                values = [
                    item["metrics"][k][method]
                    for item in regime_sessions if k in item["metrics"]
                ]
                regime_performance[regime][method][str(k)] = {
                    "sessions": len(values),
                    "top10_precision": float(np.mean([v["top10_precision"] for v in values])) if values else None,
                    "top1pct_capture": float(np.mean([v["top1pct_capture"] for v in values])) if values else None,
                    "gt5_hit_rate": float(np.mean([v["gt5_hit_rate"] for v in values])) if values else None,
                    "ndcg_returns": float(np.mean([v["ndcg_returns"] for v in values if v["ndcg_returns"] is not None])) if any(v["ndcg_returns"] is not None for v in values) else None,
                }

    yearly_performance = {}
    for year in sorted({item["year"] for item in session_results}):
        yearly_performance[str(year)] = {}
        year_sessions = [item for item in session_results if item["year"] == year]
        for method in METHODS:
            yearly_performance[str(year)][method] = {}
            for k in KS:
                values = [
                    item["metrics"][k][method]
                    for item in year_sessions if k in item["metrics"]
                ]
                yearly_performance[str(year)][method][str(k)] = {
                    "sessions": len(values),
                    "top10_precision": float(np.mean([v["top10_precision"] for v in values])) if values else None,
                    "top1pct_capture": float(np.mean([v["top1pct_capture"] for v in values])) if values else None,
                    "gt5_hit_rate": float(np.mean([v["gt5_hit_rate"] for v in values])) if values else None,
                    "ndcg_returns": float(np.mean([v["ndcg_returns"] for v in values if v["ndcg_returns"] is not None])) if any(v["ndcg_returns"] is not None for v in values) else None,
                }

    missed_counter = Counter(row["symbol"] for row in missed_records
                             if row["shortlist_k"] == 10)
    top_missed = [
        {"symbol": symbol, "missed_top10_events": count}
        for symbol, count in missed_counter.most_common(100)
    ]
    return {
        "status": "evaluated",
        "phase": "Mission 100 Phase 2",
        "sessions_evaluated": len(session_results),
        "first_date": session_results[0]["date"],
        "last_date": session_results[-1]["date"],
        "methods": summaries,
        "ranking_stability": stability,
        "performance_by_universe_breadth_regime": regime_performance,
        "performance_by_year": yearly_performance,
        "top_missed_gainers": top_missed,
        "missed_gainer_events": missed_records,
        "false_positive_events": false_positive_records,
        "unlabelled_selected_events": unlabelled_selected_records,
        "daily_metrics": daily_records,
        "evidence_family_presence": {
            f"{outcome}_{family}": count
            for (outcome, family), count in sorted(family_attribution.items())
        },
        "limitations": [
            "AMFI point-in-time categories are assigned by archived NSE symbol; historical ISIN security-master crosswalks are not present in this source archive, so ambiguous AMFI symbols are excluded.",
            "Forward returns use unadjusted NSE bhavcopy close prices. Corporate actions can distort labels; these results are descriptive and not a production release gate.",
            "BZ trade-to-trade equity is included in discovery universe and must be separately excluded by the execution filter.",
            "No bid/ask spread, order-book depth, market impact, slippage or fill simulation is available from daily bhavcopy.",
            "The first five calendar days after each AMFI half-year boundary are excluded under the repository's conservative publication policy.",
            "This is historical ranking evaluation, not a fitted or calibrated probability model.",
        ],
    }


def main():
    panel, paths = load_market_panel()
    snapshots, amfi_manifest = load_amfi_snapshots()
    eligible = attach_point_in_time_amfi(panel, snapshots)
    report = evaluate(eligible)
    report["data_audit"] = {
        "parquet_partitions": len(paths),
        "raw_rows": int(len(panel)),
        "point_in_time_eligible_rows": int(len(eligible)),
        "unique_eligible_symbols": int(eligible["SYMBOL"].nunique()) if not eligible.empty else 0,
        "sessions_in_source": int(panel["DATE"].nunique()),
        "sessions_with_amfi_membership": int(eligible["DATE"].nunique()) if not eligible.empty else 0,
        "amfi_snapshots": [
            {"id": s["id"], "valid_from": s["valid_from"].date().isoformat(),
             "valid_to": s["valid_to"].date().isoformat(),
             "mapped_symbols": len(s["mapping"]), "ambiguous_symbols_excluded": s["ambiguous_symbols"]}
            for s in snapshots
        ],
        "amfi_manifest_sha256": __import__("hashlib").sha256(
            (DATA / "amfi_history" / "manifest.json").read_bytes()
        ).hexdigest(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    pd.DataFrame(report.get("missed_gainer_events", [])).to_csv(
        OUT / "missed_gainer_events.csv", index=False
    )
    pd.DataFrame(report.get("false_positive_events", [])).to_csv(
        OUT / "false_positive_events.csv", index=False
    )
    pd.DataFrame(report.get("unlabelled_selected_events", [])).to_csv(
        OUT / "unlabelled_selected_events.csv", index=False
    )
    pd.DataFrame(report.get("daily_metrics", [])).to_csv(
        OUT / "daily_metrics.csv", index=False
    )
    pd.DataFrame(report.get("top_missed_gainers", [])).to_csv(
        OUT / "top_missed_gainers.csv", index=False
    )
    summary_rows = []
    for method, by_k in report.get("methods", {}).items():
        for k, values in by_k.items():
            avg = values.get("session_average", {})
            pooled = values.get("pooled", {})
            summary_rows.append({"method": method, "k": int(k), **avg,
                                 "mean_universe_n": pooled.get("mean_universe_n"),
                                 "sessions": pooled.get("sessions")})
    pd.DataFrame(summary_rows).to_csv(OUT / "method_summary.csv", index=False)
    print(json.dumps({
        "status": report["status"],
        "sessions_evaluated": report.get("sessions_evaluated", 0),
        "first_date": report.get("first_date"),
        "last_date": report.get("last_date"),
        "eligible_rows": report["data_audit"]["point_in_time_eligible_rows"],
        "report": str((OUT / "report.json").relative_to(ROOT)),
        "limitations": report.get("limitations", []),
    }, indent=2))


if __name__ == "__main__":
    main()
