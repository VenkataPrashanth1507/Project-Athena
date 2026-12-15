#!/usr/bin/env python3
"""Evaluate frozen Athena daily rankings against later NSE exchange sessions.

This is a research scorecard, not a trading P&L statement. Outcomes use raw,
unadjusted NSE open-to-close prices, with the overnight gap reported separately, until
corporate-action adjustment is independently verified.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from point_in_time_universe import load_amfi_snapshots, reconstruct_point_in_time_universe
from build_audited_training_panel import audit_amfi_history, verify_source_sessions

HORIZONS = (1, 5, 10, 20)
TOP_KS = (5, 10, 15, 20)
RANKERS = {
    "V2": ("v2Top50", "rank", "symbol", "series", "isin"),
    "V3": ("v3Top50", "V3_RANK", "SYMBOL", "SERIES", "ISIN"),
    "Precision-first": ("precisionFirstTop50", "PRECISION_RANK", "SYMBOL", "SERIES", "ISIN"),
    "Liquidity-aware": ("liquidityAwareTop50", "LAF_RANK", "SYMBOL", "SERIES", "ISIN"),
}


def _json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read {path}: {type(exc).__name__}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return value


def load_verified_prices(root: Path) -> tuple[pd.DataFrame, list[str], dict[str, Any]]:
    manifest = _json(root / "data" / "manifest.json")
    sessions = sorted(str(value) for value in manifest.get("sessions", {}))
    if not sessions:
        raise ValueError("NSE manifest contains no verified sessions")
    source_audit = verify_source_sessions(root, manifest)
    if not source_audit.get("all_verified"):
        raise ValueError("NSE raw source provenance failed verification; daily scorecard withheld")
    amfi_audit = audit_amfi_history(root)
    if not amfi_audit.get("valid"):
        raise ValueError("AMFI point-in-time source audit failed; daily scorecard withheld")
    partitions = sorted((root / "data" / "normalized").glob("sec_bhavdata_full_*.parquet"))
    if not partitions:
        raise FileNotFoundError("No normalized NSE Parquet partitions found")
    frame = pd.concat([pd.read_parquet(path) for path in partitions], ignore_index=True, sort=False)
    required = {"EXCHANGE_DATE", "SYMBOL", "SERIES", "OPEN_PRICE", "CLOSE_PRICE"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError("NSE history is missing: " + ", ".join(sorted(missing)))
    frame["DATE"] = pd.to_datetime(frame["EXCHANGE_DATE"], errors="coerce").dt.strftime("%Y-%m-%d")
    frame["SYMBOL"] = frame["SYMBOL"].astype("string").str.strip().str.upper()
    frame["SERIES"] = frame["SERIES"].astype("string").str.strip().str.upper()
    frame["OPEN_PRICE"] = pd.to_numeric(frame["OPEN_PRICE"], errors="coerce")
    frame["CLOSE_PRICE"] = pd.to_numeric(frame["CLOSE_PRICE"], errors="coerce")
    frame = frame.loc[frame["SERIES"].eq("EQ")].copy()
    if frame["DATE"].isna().any():
        raise ValueError("NSE history contains invalid exchange dates")
    if frame.duplicated(["DATE", "SYMBOL", "SERIES"]).any():
        raise ValueError("Duplicate NSE date/symbol/series rows; refusing scorecard")
    actual_dates = set(frame["DATE"].dropna().unique())
    if actual_dates != set(sessions):
        raise ValueError("NSE manifest and normalized Parquet session coverage differ")
    snapshots = load_amfi_snapshots(root)
    frame, pit = reconstruct_point_in_time_universe(frame, snapshots)
    return frame, sessions, {
        "verified_sessions": len(sessions),
        "first_session": sessions[0],
        "latest_session": sessions[-1],
        "normalized_eq_rows": int(len(frame)),
        "pit": pit,
        "nse_source_provenance": source_audit,
        "amfi_history_audit": {
            "valid": bool(amfi_audit.get("valid")),
            "snapshots": int(amfi_audit.get("snapshots", 0)),
            "valid_snapshots": int(amfi_audit.get("valid_snapshots", 0)),
            "latest_snapshot_as_of": amfi_audit.get("latest_snapshot_as_of"),
        },
        "price_basis": "NSE EQ CLOSE_PRICE; raw and not corporate-action adjusted",
    }


def attach_frozen_focus_archive(
    shadow: dict[str, Any],
    focus_payload: dict[str, Any] | None,
    expected_date: str,
) -> dict[str, Any]:
    """Attach the exact published focus list; never regenerate historical picks."""
    result = dict(shadow)
    if (
        isinstance(focus_payload, dict)
        and focus_payload.get("asOf") == expected_date
        and isinstance(focus_payload.get("candidates"), list)
    ):
        result["_frozenFocusList"] = focus_payload
    return result


def attach_frozen_entry_ranking_archive(
    shadow: dict[str, Any],
    ranking_payload: dict[str, Any] | None,
    expected_date: str,
) -> dict[str, Any]:
    """Attach only a complete, exact-date immutable Entry Opportunity ranking."""
    result = dict(shadow)
    if not isinstance(ranking_payload, dict) or ranking_payload.get("asOf") != expected_date:
        return result
    ranked = ranking_payload.get("rankedCandidates")
    if (
        ranking_payload.get("entryScoringVersion") not in {2, 3}
        or not isinstance(ranked, list)
        or not ranked
        or ranking_payload.get("rankCount") != len(ranked)
    ):
        raise ValueError(f"Entry-opportunity ranking archive is invalid for {expected_date}")
    seen: set[tuple[str, str, str]] = set()
    for row in ranked:
        if not isinstance(row, dict):
            raise ValueError(f"Entry-opportunity ranking row is invalid for {expected_date}")
        key = (
            str(row.get("symbol") or "").strip().upper(),
            str(row.get("series") or "").strip().upper(),
            str(row.get("isin") or "").strip().upper(),
        )
        if not all(key) or key in seen:
            raise ValueError(f"Entry-opportunity ranking identity is missing or duplicated for {expected_date}")
        seen.add(key)
        for field in ("consensusRank", "entryOpportunityRank"):
            try:
                rank = int(row.get(field))
            except (TypeError, ValueError, OverflowError):
                raise ValueError(f"Entry-opportunity ranking field {field} is invalid for {expected_date}")
            if rank < 1:
                raise ValueError(f"Entry-opportunity ranking field {field} is invalid for {expected_date}")
    for field in ("consensusRank", "entryOpportunityRank"):
        ranks = sorted(int(row[field]) for row in ranked)
        if ranks != list(range(1, len(ranked) + 1)):
            raise ValueError(f"Entry-opportunity ranking field {field} is not a complete ordinal sequence for {expected_date}")
    result["_frozenEntryOpportunityRankings"] = ranking_payload
    return result


def _version_suffix(ranking_algorithm_version: str | None) -> str:
    return "-v3.2" if ranking_algorithm_version == "athena-v3.2" else "-v3.1" if ranking_algorithm_version == "athena-v3.1" else ""


def resolve_shadow_archive_path(root: Path, expected_date: str) -> Path | None:
    """Prefer the newest versioned same-session shadow; preserve older archives."""
    directory = Path(root) / "data" / "shadow" / "daily"
    for suffix in ("-v3.2", "-v3.1"):
        versioned = directory / f"{expected_date}{suffix}.json"
        if versioned.is_file():
            return versioned
    legacy = directory / f"{expected_date}.json"
    if legacy.is_file():
        return legacy
    return None


def resolve_shadow_archive_dates(root: Path) -> list[str]:
    """Return one session key per date, ignoring version suffix duplicates."""
    directory = Path(root) / "data" / "shadow" / "daily"
    dates: set[str] = set()
    for path in directory.glob("*.json"):
        stem = path.stem
        candidate = stem[:10]
        try:
            if len(candidate) == 10:
                pd.Timestamp(candidate)
                if pd.Timestamp(candidate).strftime("%Y-%m-%d") == candidate:
                    dates.add(candidate)
        except (TypeError, ValueError, OverflowError):
            continue
    return sorted(dates)


def resolve_versioned_session_archive(
    root: Path,
    subdirectory: str,
    expected_date: str,
    ranking_algorithm_version: str | None,
) -> Path | None:
    """Resolve an exact-version daily archive; never attach V3.0 to V3.1."""
    directory = Path(root) / "data" / subdirectory
    suffix = _version_suffix(ranking_algorithm_version)
    candidate = directory / f"{expected_date}{suffix}.json"
    return candidate if candidate.is_file() else None


def resolve_consensus_archive_path(
    root: Path,
    expected_date: str,
    ranking_algorithm_version: str | None = None,
) -> Path | None:
    """Resolve consensus whose source ranker version matches the shadow archive."""
    directory = Path(root) / "data" / "consensus" / "daily"
    if ranking_algorithm_version in {"athena-v3.1", "athena-v3.2"}:
        suffix = "-v2-v3.2" if ranking_algorithm_version == "athena-v3.2" else "-v2-v3.1"
        candidate = directory / f"{expected_date}{suffix}.json"
        return candidate if candidate.is_file() else None
    candidate = directory / f"{expected_date}-v2.json"
    if candidate.is_file():
        return candidate
    legacy = directory / f"{expected_date}.json"
    return legacy if legacy.is_file() else None


def attach_frozen_consensus_archive(
    shadow: dict[str, Any],
    consensus_payload: dict[str, Any] | None,
    expected_date: str,
) -> dict[str, Any]:
    """Attach the exact published mean-rank consensus; never recreate history."""
    result = dict(shadow)
    if (
        isinstance(consensus_payload, dict)
        and consensus_payload.get("asOf") == expected_date
        and isinstance(consensus_payload.get("candidates"), list)
    ):
        result["_frozenMeanRankConsensus"] = consensus_payload
    return result


def _rank_rows(shadow: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    output: dict[str, list[dict[str, Any]]] = {}
    for name, (key, rank_field, symbol_field, series_field, isin_field) in RANKERS.items():
        if key not in shadow or not isinstance(shadow.get(key), list):
            continue
        rows = []
        raw = shadow[key]
        for row in raw:
            if not isinstance(row, dict):
                continue
            try:
                rank = int(row.get(rank_field))
            except (TypeError, ValueError, OverflowError):
                continue
            symbol = str(row.get(symbol_field) or "").strip().upper()
            series = str(row.get(series_field) or "").strip().upper()
            isin = str(row.get(isin_field) or "").strip().upper()
            if rank < 1 or not symbol or series != "EQ" or len(isin) != 12 or not isin.startswith("INE"):
                continue
            rows.append({
                "rank": rank,
                "symbol": symbol,
                "series": series,
                "isin": isin,
                "marketCapClass": str(row.get("marketCapClass") or row.get("MARKET_CAP_CLASS") or ""),
            })
            if rows[-1]["marketCapClass"] not in {"Small Cap", "Mid Cap"}:
                rows.pop()
        output[name] = sorted(rows, key=lambda x: (x["rank"], x["symbol"]))
    if shadow.get("rankingAlgorithmVersion") == "athena-v3.1":
        output["V3.1"] = output.pop("V3")
        output["Precision-first v3.1"] = output.pop("Precision-first")
    elif shadow.get("rankingAlgorithmVersion") == "athena-v3.2":
        output["V3.2"] = output.pop("V3")
        output["Precision-first v3.2"] = output.pop("Precision-first")
        output["Liquidity-aware v3.2"] = output.pop("Liquidity-aware", [])
    # Mean-rank consensus is also a published daily artifact. Do not
    # regenerate historical ranks with the latest aggregation code.
    consensus = shadow.get("_frozenMeanRankConsensus")
    consensus_rows = consensus.get("candidates", []) if isinstance(consensus, dict) else []
    frozen_consensus = []
    for index, row in enumerate(consensus_rows, start=1):
        if not isinstance(row, dict):
            continue
        try:
            rank = int(row.get("cumulativeRank", index))
        except (TypeError, ValueError, OverflowError):
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        series = str(row.get("series") or "").strip().upper()
        isin = str(row.get("isin") or "").strip().upper()
        market_cap = str(row.get("marketCapClass") or "")
        if (
            rank < 1 or not symbol or series != "EQ"
            or len(isin) != 12 or not isin.startswith("INE")
            or market_cap not in {"Small Cap", "Mid Cap"}
        ):
            continue
        frozen_consensus.append({
            "rank": rank, "symbol": symbol, "series": series,
            "isin": isin, "marketCapClass": market_cap,
        })
    output["Mean-rank consensus"] = sorted(
        frozen_consensus, key=lambda x: (x["rank"], x["symbol"])
    )
    # RRF Top-5 is a published daily forecast, not a reproducible model
    # function to rerun with today's code. Missing/mismatched frozen archives
    # stay unavailable instead of silently rewriting historical predictions.
    focus = shadow.get("_frozenFocusList")
    focus_rows = focus.get("candidates", []) if isinstance(focus, dict) else []
    frozen_focus = []
    for index, row in enumerate(focus_rows, start=1):
        if not isinstance(row, dict):
            continue
        try:
            rank = int(row.get("rank", index))
        except (TypeError, ValueError, OverflowError):
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        series = str(row.get("series") or "").strip().upper()
        isin = str(row.get("isin") or "").strip().upper()
        market_cap = str(row.get("marketCapClass") or "")
        if (
            rank < 1 or not symbol or series != "EQ"
            or len(isin) != 12 or not isin.startswith("INE")
            or market_cap not in {"Small Cap", "Mid Cap"}
        ):
            continue
        frozen_focus.append({
            "rank": rank, "symbol": symbol, "series": series,
            "isin": isin, "marketCapClass": market_cap,
        })
    output["RRF Top-5"] = sorted(frozen_focus, key=lambda x: (x["rank"], x["symbol"]))

    # A paired comparison built from one exact frozen candidate cohort:
    # raw RRF ordering versus its separate Entry Opportunity V2 ordering.
    entry_archive = shadow.get("_frozenEntryOpportunityRankings")
    entry_rows = entry_archive.get("rankedCandidates", []) if isinstance(entry_archive, dict) else []
    entry_version = (
        int(entry_archive.get("entryScoringVersion", 2))
        if isinstance(entry_archive, dict) else 2
    )
    entry_model_name = "Entry Opportunity V3" if entry_version >= 3 else "Entry Opportunity V2"
    for model, rank_field in (
        ("Raw RRF Discovery", "consensusRank"),
        (entry_model_name, "entryOpportunityRank"),
    ):
        rows = []
        for row in entry_rows:
            if not isinstance(row, dict):
                continue
            try:
                rank = int(row.get(rank_field))
            except (TypeError, ValueError, OverflowError):
                continue
            symbol = str(row.get("symbol") or "").strip().upper()
            series = str(row.get("series") or "").strip().upper()
            isin = str(row.get("isin") or "").strip().upper()
            market_cap = str(row.get("marketCapClass") or "")
            if (
                rank < 1 or not symbol or series != "EQ"
                or len(isin) != 12 or not isin.startswith("INE")
                or market_cap not in {"Small Cap", "Mid Cap"}
            ):
                continue
            rows.append({
                "rank": rank, "symbol": symbol, "series": series,
                "isin": isin, "marketCapClass": market_cap,
                "consensusScore": row.get("consensusScore"),
                "entryOpportunityScore": row.get("entryOpportunityScore"),
                "entryStatus": row.get("entryStatus"),
            })
        output[model] = sorted(rows, key=lambda x: (x["rank"], x["symbol"]))
    return output


def _row_lookup(prices: pd.DataFrame) -> tuple[dict[tuple[str, str, str, str], dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    lookup: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    eligible_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in prices.itertuples(index=False):
        date = str(row.DATE)
        symbol = "" if pd.isna(row.SYMBOL) else str(row.SYMBOL).upper()
        series = "" if pd.isna(row.SERIES) else str(row.SERIES).upper()
        isin = "" if pd.isna(row.ISIN) else str(row.ISIN).upper()
        open_price = None if pd.isna(row.OPEN_PRICE) else float(row.OPEN_PRICE)
        close = None if pd.isna(row.CLOSE_PRICE) else float(row.CLOSE_PRICE)
        item = {
            "date": date, "symbol": symbol, "series": series, "isin": isin,
            "marketCapClass": "" if pd.isna(row.MARKET_CAP_CLASS) else str(row.MARKET_CAP_CLASS),
            "pitEligible": bool(row.PIT_ELIGIBLE), "open": open_price, "close": close,
            "mappingStatus": str(row.PIT_MAPPING_STATUS),
        }
        if isin:
            lookup[(date, symbol, series, isin)] = item
        if item["pitEligible"] and close is not None and close > 0:
            eligible_by_date[date].append(item)
    return lookup, eligible_by_date


def _candidate_outcome(
    candidate: dict[str, Any],
    forecast_date: str,
    entry_date: str,
    target_date: str,
    lookup: dict[tuple[str, str, str, str], dict[str, Any]],
) -> dict[str, Any]:
    key = (forecast_date, candidate["symbol"], candidate["series"], candidate["isin"])
    forecast = lookup.get(key)
    if forecast is None:
        return {"status": "identity_or_pit_unverified", "returnPct": None}
    if not forecast["pitEligible"] or forecast["marketCapClass"] not in {"Small Cap", "Mid Cap"}:
        return {"status": "not_pit_eligible_at_forecast", "returnPct": None}
    entry = lookup.get((entry_date, candidate["symbol"], candidate["series"], candidate["isin"]))
    target = lookup.get((target_date, candidate["symbol"], candidate["series"], candidate["isin"]))
    if entry is None or target is None:
        return {"status": "target_identity_unverified", "returnPct": None}
    if entry.get("open") is None or target.get("close") is None:
        return {"status": "missing_or_invalid_entry_open_or_exit_close", "returnPct": None}
    if entry["open"] <= 0 or target["close"] <= 0:
        return {"status": "missing_or_invalid_entry_open_or_exit_close", "returnPct": None}
    forecast_close = forecast.get("close")
    overnight_gap = (
        (entry["open"] / forecast_close - 1.0) * 100.0
        if forecast_close is not None and forecast_close > 0 else None
    )
    close_to_close = (
        (target["close"] / forecast_close - 1.0) * 100.0
        if forecast_close is not None and forecast_close > 0 else None
    )
    return {
        "status": "scored_raw_open_to_close",
        "forecastClose": forecast_close,
        "entryDate": entry_date,
        "entryOpen": entry["open"],
        "targetDate": target_date,
        "targetClose": target["close"],
        "overnightGapPct": overnight_gap,
        "closeToCloseReturnPct": close_to_close,
        "returnPct": (target["close"] / entry["open"] - 1.0) * 100.0,
    }


def _metrics(
    candidates: list[dict[str, Any]],
    outcomes: list[dict[str, Any]],
    benchmark_returns: list[float],
    top_k: int,
    horizon: int,
) -> dict[str, Any]:
    by_rank = sorted(zip(candidates, outcomes), key=lambda pair: pair[0]["rank"])
    available = [(candidate, outcome) for candidate, outcome in by_rank
                 if outcome.get("returnPct") is not None]
    returns = [float(outcome["returnPct"]) for _, outcome in available]
    benchmark = sum(benchmark_returns) / len(benchmark_returns) if benchmark_returns else None
    # Recall/precision need the universe-level returns keyed by ISIN; supplied
    # by the caller on each daily evaluation to avoid treating a list-only
    # sample as the market universe.
    return {
        "horizonSessions": horizon,
        "requestedTopK": top_k,
        "availableRankedCandidates": min(top_k, len(candidates)),
        "scoredCandidates": len(available),
        "outcomeCoveragePct": round(100.0 * len(available) / max(1, min(top_k, len(candidates))), 2),
        "meanReturnPct": sum(returns) / len(returns) if returns else None,
        "medianReturnPct": float(pd.Series(returns).median()) if returns else None,
        "positiveHitRatePct": 100.0 * sum(value > 0 for value in returns) / len(returns) if returns else None,
        "negativeRatePct": 100.0 * sum(value < 0 for value in returns) / len(returns) if returns else None,
        "bestReturnPct": max(returns) if returns else None,
        "worstReturnPct": min(returns) if returns else None,
        "universeMeanReturnPct": benchmark,
        "excessVsUniverseMeanPct": (
            (sum(returns) / len(returns)) - benchmark if returns and benchmark is not None else None
        ),
        "returnBasis": "raw next-session open-to-horizon-close; gross of execution costs",
        "status": "scored" if returns else "pending_or_unscored",
    }


def evaluate_forecast(
    shadow: dict[str, Any],
    sessions: list[str],
    lookup: dict[tuple[str, str, str, str], dict[str, Any]],
    eligible_by_date: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    forecast_date = str(shadow.get("asOf") or "")
    if shadow.get("status") != "shadow_rankings_only":
        raise ValueError("Only frozen rank-only shadow snapshots can be evaluated")
    if shadow.get("predictedReturns") is not False or shadow.get("probabilities") is not False:
        raise ValueError("Unexpected shadow payload: this evaluator expects rank-only outputs")
    if forecast_date not in sessions:
        raise ValueError(f"Forecast session {forecast_date} is absent from verified NSE manifest")
    index = sessions.index(forecast_date)
    ranked_models = _rank_rows(shadow)
    daily_models = []
    entry_date = sessions[index + 1] if index + 1 < len(sessions) else None
    horizon_sessions: dict[int, str | None] = {}
    for horizon in HORIZONS:
        target_index = index + horizon
        horizon_sessions[horizon] = sessions[target_index] if target_index < len(sessions) else None
    for model, ranked in ranked_models.items():
        for k in TOP_KS:
            if model == "RRF Top-5" and k > 5:
                daily_models.append({
                    "model": model, "topK": k, "status": "unsupported_list_length",
                    "candidateCount": len(ranked), "scoredCandidateCount": 0,
                    "note": "RRF focus-list output is capped at five; it is not padded to 10/15/20.",
                    "horizons": [],
                })
                continue
            if not ranked:
                missing_archive = (
                    (model == "RRF Top-5" and not isinstance(shadow.get("_frozenFocusList"), dict))
                    or (model == "Mean-rank consensus" and not isinstance(shadow.get("_frozenMeanRankConsensus"), dict))
                    or (model in {"Raw RRF Discovery", "Entry Opportunity V2", "Entry Opportunity V3"}
                        and not isinstance(shadow.get("_frozenEntryOpportunityRankings"), dict))
                )
                daily_models.append({
                    "model": model, "topK": k,
                    "status": "missing_frozen_archive" if missing_archive else "no_candidates",
                    "candidateCount": 0, "scoredCandidateCount": 0, "horizons": [],
                })
                continue
            candidates = ranked[:k]
            per_horizon = []
            for horizon in HORIZONS:
                target_date = horizon_sessions[horizon]
                if target_date is None or entry_date is None:
                    per_horizon.append({
                        "horizonSessions": horizon, "entryDate": entry_date, "targetDate": target_date,
                        "status": "pending_target_session", "scoredCandidates": 0,
                        "requestedTopK": k, "outcomeCoveragePct": 0,
                        "meanReturnPct": None, "medianReturnPct": None,
                        "positiveHitRatePct": None, "negativeRatePct": None,
                        "bestReturnPct": None, "worstReturnPct": None,
                        "universeMeanReturnPct": None, "excessVsUniverseMeanPct": None,
                        "returnBasis": "raw next-session open-to-horizon-close; gross of execution costs",
                    })
                    continue
                outcomes = [
                    _candidate_outcome(row, forecast_date, entry_date, target_date, lookup)
                    for row in candidates
                ]
                benchmark_rows = eligible_by_date.get(forecast_date, [])
                benchmark_returns = []
                benchmark_by_isin: dict[str, float] = {}
                for item in benchmark_rows:
                    entry = lookup.get((entry_date, item["symbol"], item["series"], item["isin"]))
                    target = lookup.get((target_date, item["symbol"], item["series"], item["isin"]))
                    if (
                        entry and entry.get("open") is not None and entry["open"] > 0
                        and target and target.get("close") is not None and target["close"] > 0
                    ):
                        value = (target["close"] / entry["open"] - 1.0) * 100.0
                        benchmark_returns.append(value)
                        benchmark_by_isin[item["isin"]] = value
                scored = [x for x in outcomes if x.get("returnPct") is not None]
                metrics = _metrics(candidates, outcomes, benchmark_returns, k, horizon)
                actual_top_isins = {
                    isin for isin, _ in sorted(benchmark_by_isin.items(), key=lambda pair: pair[1], reverse=True)[:k]
                }
                selected_isins = {
                    row["isin"] for row, outcome in zip(candidates, outcomes)
                    if outcome.get("returnPct") is not None
                }
                overlap = len(selected_isins & actual_top_isins)
                metrics.update({
                    "entryDate": entry_date,
                    "targetDate": target_date,
                    "status": "scored" if scored else "no_candidates_scored",
                    "actualTopKUniverseCount": len(actual_top_isins),
                    "selectedScoredCount": len(selected_isins),
                    "actualTopKHits": overlap,
                    "precisionAtKActualTopPerformersPct": 100.0 * overlap / max(1, len(selected_isins)) if selected_isins else None,
                    "recallAtKActualTopPerformersPct": 100.0 * overlap / max(1, len(actual_top_isins)) if actual_top_isins else None,
                })
                per_horizon.append(metrics)
            daily_models.append({
                "model": model, "topK": k, "status": "available",
                "candidateCount": min(k, len(ranked)),
                "scoredCandidateCount": None,
                "rankedCandidates": [
                    {"rank": row["rank"], "symbol": row["symbol"], "series": row["series"],
                     "isin": row["isin"], "outcomes": [
                        {
                            "horizonSessions": horizon,
                            "entryDate": entry_date,
                            "targetDate": horizon_sessions[horizon],
                            **(_candidate_outcome(row, forecast_date, entry_date, horizon_sessions[horizon], lookup)
                               if entry_date and horizon_sessions[horizon] else {"status": "pending_target_session", "returnPct": None}),
                        } for horizon in HORIZONS
                     ]}
                    for row in candidates
                ],
                "horizons": per_horizon,
                "note": "Ranking only; no predicted percentage return or calibrated probability is available.",
            })
    cases = []
    for model, rows in ranked_models.items():
        row = next((item for item in rows if item["symbol"] == "OLAELEC"), None)
        if row:
            case_outcomes = []
            for horizon in HORIZONS:
                target_date = horizon_sessions[horizon]
                case_outcomes.append({
                    "horizonSessions": horizon,
                    "entryDate": entry_date,
                    "targetDate": target_date,
                    **(_candidate_outcome(row, forecast_date, entry_date, target_date, lookup)
                       if entry_date and target_date else {"status": "pending_target_session", "returnPct": None}),
                })
            cases.append({
                "model": model, **row, "status": "ranked",
                "selectedAtTopK": {str(k): row["rank"] <= k for k in TOP_KS},
                "outcomes": case_outcomes,
            })
        else:
            cases.append({
                "model": model, "symbol": "OLAELEC", "rank": None,
                "status": "not_in_published_ranking",
                "selectedAtTopK": {str(k): False for k in TOP_KS},
            })
    return {
        "schemaVersion": 3 if shadow.get("rankingAlgorithmVersion") == "athena-v3.2" else 2 if shadow.get("rankingAlgorithmVersion") == "athena-v3.1" else 1,
        "rankingAlgorithmVersion": str(shadow.get("rankingAlgorithmVersion") or "legacy-v3.0"),
        "forecastDate": forecast_date,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "dataAsOf": sessions[-1],
        "models": daily_models,
        "archiveAvailability": {
            "RRF Top-5": isinstance(shadow.get("_frozenFocusList"), dict),
            "Mean-rank consensus": isinstance(shadow.get("_frozenMeanRankConsensus"), dict),
            "Raw RRF Discovery": isinstance(shadow.get("_frozenEntryOpportunityRankings"), dict),
            "Entry Opportunity V2": (
                isinstance(shadow.get("_frozenEntryOpportunityRankings"), dict)
                and shadow["_frozenEntryOpportunityRankings"].get("entryScoringVersion") == 2
            ),
            "Entry Opportunity V3": (
                isinstance(shadow.get("_frozenEntryOpportunityRankings"), dict)
                and shadow["_frozenEntryOpportunityRankings"].get("entryScoringVersion") == 3
            ),
        },
        "caseStudies": cases,
        "dataQuality": {
            "returnBasis": "Raw NSE EQ entry-open to horizon-close return. Gross of brokerage, slippage and taxes; overnight gap is reported separately.",
            "pitUniverse": "Only exact AMFI symbol/ISIN mappings in the conservative snapshot interval are eligible.",
            "sourcePolicy": "NSE full Bhavcopy is used for research outcomes. ML training remains disabled until NSE data-use rights for the intended training use and corporate-action-adjusted labels are independently verified.",
            "maxForecastDate": forecast_date,
        },
    }


def aggregate_scorecard(daily_reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[tuple[str, int, int], list[dict[str, Any]]] = defaultdict(list)
    for report in daily_reports:
        for model in report.get("models", []):
            if model.get("status") != "available":
                continue
            for horizon in model.get("horizons", []):
                if horizon.get("status") == "scored":
                    buckets[(model["model"], int(model["topK"]), int(horizon["horizonSessions"]))].append(horizon)
    result = []
    for (model, top_k, horizon), rows in sorted(buckets.items()):
        def mean(field: str) -> float | None:
            values = [float(row[field]) for row in rows if row.get(field) is not None]
            return sum(values) / len(values) if values else None
        scored = sum(int(row.get("scoredCandidates", 0)) for row in rows)
        possible = sum(int(row.get("availableRankedCandidates", 0)) for row in rows)
        wins = sum(float(row["positiveHitRatePct"]) * int(row["scoredCandidates"]) / 100.0
                   for row in rows if row.get("positiveHitRatePct") is not None)
        hit_count = sum(int(row.get("scoredCandidates", 0)) for row in rows)
        result.append({
            "model": model, "topK": top_k, "horizonSessions": horizon,
            "forecastDatesScored": len(rows), "scoredPredictions": scored,
            "predictionCoveragePct": round(100.0 * scored / max(1, possible), 2),
            "meanReturnPctPerForecastDate": mean("meanReturnPct"),
            "meanOfDailyMedianReturnPct": mean("medianReturnPct"),
            "positiveHitRatePct": 100.0 * wins / hit_count if hit_count else None,
            "meanExcessVsUniversePct": mean("excessVsUniverseMeanPct"),
            "meanPrecisionAtKActualTopPerformersPct": mean("precisionAtKActualTopPerformersPct"),
            "meanRecallAtKActualTopPerformersPct": mean("recallAtKActualTopPerformersPct"),
            "returnBasis": "raw next-session open-to-horizon-close; gross of execution costs",
        })
    return result


def load_model_challenger_summary(root: Path) -> dict[str, Any]:
    """Do not load legacy broker-specific challenger artifacts in NSE-only mode."""
    return {
        "status": "disabled_nse_only_mode",
        "trainingStarted": False,
        "releaseReady": False,
        "probabilitiesAllowed": False,
        "predictedReturnsAllowed": False,
        "topCandidates": [],
        "note": "Legacy broker-specific challenger artifacts are not loaded or displayed in NSE-only mode.",
    }

def build(root: Path, output_dir: Path) -> dict[str, Any]:
    root = Path(root).resolve()
    output_dir = Path(output_dir)
    output_dir = output_dir if output_dir.is_absolute() else root / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    prices, sessions, source_meta = load_verified_prices(root)
    lookup, eligible_by_date = _row_lookup(prices)
    reports = []
    for forecast_date in resolve_shadow_archive_dates(root):
        path = resolve_shadow_archive_path(root, forecast_date)
        if path is None:
            continue
        shadow = _json(path)
        ranking_version = str(shadow.get("rankingAlgorithmVersion") or "legacy-v3.0")
        focus_path = resolve_versioned_session_archive(
            root, "focus/daily", forecast_date, ranking_version
        )
        if focus_path is not None:
            shadow = attach_frozen_focus_archive(shadow, _json(focus_path), forecast_date)
        ranking_path = resolve_versioned_session_archive(
            root, "focus/rankings/daily", forecast_date, ranking_version
        )
        if ranking_path is not None:
            shadow = attach_frozen_entry_ranking_archive(
                shadow, _json(ranking_path), forecast_date
            )
        consensus_path = resolve_consensus_archive_path(root, forecast_date, ranking_version)
        if consensus_path is not None:
            shadow = attach_frozen_consensus_archive(shadow, _json(consensus_path), forecast_date)
        report = evaluate_forecast(shadow, sessions, lookup, eligible_by_date)
        report["rankingAlgorithmVersion"] = ranking_version
        suffix = _version_suffix(ranking_version)
        out = output_dir / "daily" / (report["forecastDate"] + suffix + ".json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        reports.append(report)
    latest = max(reports, key=lambda x: x["forecastDate"]) if reports else None
    scorecard = aggregate_scorecard(reports)
    matured_dates = {
        report["forecastDate"]
        for report in reports
        if any(
            horizon.get("status") == "scored"
            for model in report.get("models", [])
            for horizon in model.get("horizons", [])
        )
    }
    pit_eligible_rows = int(source_meta.get("pit", {}).get("rows_small_mid_eq_eligible", 0))
    report_status = (
        "no_frozen_forecasts" if not reports
        else "blocked_data_quality" if pit_eligible_rows == 0
        else "available" if scorecard
        else "outcomes_pending"
    )
    current = {
        "schemaVersion": 1,
        "status": report_status,
        "maturedForecastDateCount": len(matured_dates),
        "pendingForecastDateCount": max(0, len(reports) - len(matured_dates)),
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "marketData": source_meta,
        "latestForecast": latest,
        "forecastDates": [report["forecastDate"] for report in reports],
        "forecastCount": len(reports),
        "scorecard": scorecard,
        "modelChallenger": load_model_challenger_summary(root),
        "limitations": [
            "All published shadow engines remain ranking heuristics. A high rank is not a predicted return or probability.",
            "Executable outcome evaluation begins at the open of the first session after the forecast; the horizon-session close is the exit. The overnight gap is reported separately.",
            "Returns are gross of execution costs. Multi-session raw outcomes are not yet corporate-action adjusted and may be distorted by actions during the holding period.",
            "PIT eligible universe is reconstructed from conservative AMFI validity windows and exact symbols. Unresolved/ambiguous identity rows are excluded and their coverage is reported.",
            "NSE public archive outcomes are research-only. They are not used for ML training until applicable NSE data-use rights and corporate-action-adjusted labels are independently verified.",
            "Forecast archive coverage is currently short; no model should be considered genuine or promoted on a handful of dates.",
            "RRF Top-5, mean-rank consensus and versioned Entry Opportunity rankings are evaluated only from matching immutable daily output archives; missing historical rankings are not retroactively regenerated with current code.",
            "Raw RRF Discovery and Entry Opportunity V2 use the same frozen candidate cohort; their paired comparison isolates the effect of the entry-risk penalties.",
            "The scorecard status is blocked_data_quality when the verified point-in-time Small/Mid EQ universe has no eligible rows.",
        ],
    }
    current_path = output_dir / "current.json"
    current_path.write_text(json.dumps(current, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    csv_path = output_dir / "scorecard.csv"
    rows = []
    for item in scorecard:
        rows.append(item)
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        if rows:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    dashboard_path = root / "dashboard" / "model_performance.json"
    dashboard_path.parent.mkdir(parents=True, exist_ok=True)
    dashboard_path.write_text(json.dumps(current, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return current


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "performance")
    args = parser.parse_args()
    report = build(args.root, args.output_dir)
    print(json.dumps({
        "status": report["status"], "forecast_count": report["forecastCount"],
        "scorecard_rows": len(report["scorecard"]),
        "latest_forecast": report["latestForecast"]["forecastDate"] if report["latestForecast"] else None,
        "data_as_of": report["marketData"]["latest_session"],
        "report": str(args.output_dir / "current.json"),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
