#!/usr/bin/env python3
"""Compare frozen prior-session Athena rankings with the next NSE session's actual movers.

This is a diagnostic research report. It does not retrain or modify any ranker.
Primary returns are raw target-session open-to-close and remain gross of execution costs.
"""
from __future__ import annotations

import json

import pandas as pd
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from daily_model_performance import (
    _json, _rank_rows, attach_frozen_consensus_archive,
    attach_frozen_entry_ranking_archive, attach_frozen_focus_archive,
    load_verified_prices, resolve_consensus_archive_path,
    resolve_shadow_archive_path, resolve_versioned_session_archive,
)

ROOT = Path(__file__).resolve().parents[1]
MODELS = ("V2", "V3", "Precision-first", "Mean-rank consensus", "RRF Top-5", "Raw RRF Discovery", "Entry Opportunity V2")


def attach_feature_sidecar(
    shadow: dict[str, Any],
    feature_payload: dict[str, Any] | None,
    expected_date: str,
) -> dict[str, Any]:
    """Attach only a date-matched, internally consistent immutable feature archive."""
    result = dict(shadow)
    if not isinstance(feature_payload, dict):
        return result
    feature_rows = feature_payload.get("rows")
    if feature_payload.get("asOf") != expected_date or not isinstance(feature_rows, list):
        return result
    if len(feature_rows) != int(feature_payload.get("rowCount", -1)):
        raise ValueError(f"Feature sidecar row-count mismatch for {expected_date}")
    result["featureUniverse"] = feature_rows
    source = str(feature_payload.get("source") or "")
    rank_source = feature_payload.get("rankSource")
    comparable = feature_payload.get("rankComparableToPublished")
    if rank_source is None:
        if "same verified point-in-time dashboard cross-section" in source:
            rank_source = "same_run_frozen_ranked_cross_section"
            comparable = True
        elif "verified NSE history" in source:
            rank_source = "historical_reconstruction_current_ranker_code"
            comparable = False
        else:
            rank_source = "legacy_unknown"
            comparable = False
    result["_featureUniverseMeta"] = {
        "rankSource": rank_source,
        "rankComparableToPublished": comparable is True,
    }
    return result


def summarize_feature_diagnostics(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize frozen point-in-time features without imputing missing values."""
    feature_rows = [item for item in items if isinstance(item.get("featureSnapshot"), dict)]
    feature_names = (
        "RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20",
        "CLOSE_LOCATION", "VOL_NORM_MOM", "VOLATILITY20",
        "V3_FEATURE_COVERAGE", "PRECISION_FEATURE_COVERAGE",
    )
    medians = {}
    for name in feature_names:
        values = [
            item["featureSnapshot"].get(name) for item in feature_rows
            if isinstance(item["featureSnapshot"].get(name), (int, float))
            and not isinstance(item["featureSnapshot"].get(name), bool)
        ]
        if values:
            medians[name] = sorted(values)[len(values) // 2] if len(values) % 2 else (
                sorted(values)[len(values) // 2 - 1] + sorted(values)[len(values) // 2]
            ) / 2
        else:
            medians[name] = None
    rank_medians = {}
    rank_model_names = sorted({
        model
        for item in feature_rows
        if isinstance(item.get("fullUniverseRanks"), dict)
        for model in item["fullUniverseRanks"]
    })
    for model in rank_model_names:
        values = [
            item.get("fullUniverseRanks", {}).get(model)
            for item in feature_rows
            if isinstance(item.get("fullUniverseRanks"), dict)
            and isinstance(item.get("fullUniverseRanks", {}).get(model), (int, float))
        ]
        rank_medians[model] = (
            sorted(values)[len(values) // 2] if len(values) % 2 else
            (sorted(values)[len(values) // 2 - 1] + sorted(values)[len(values) // 2]) / 2
        ) if values else None
    status_counts: dict[str, int] = {}
    for item in items:
        status = str(item.get("diagnosisStatus") or "not_diagnosed")
        status_counts[status] = status_counts.get(status, 0) + 1
    comparable_count = sum(item.get("rankComparableToPublished") is True for item in feature_rows)
    reconstructed_count = sum(item.get("rankComparableToPublished") is False for item in feature_rows)
    if feature_rows and comparable_count == len(feature_rows):
        rank_basis = "exact_same_run_frozen_rank_snapshot"
    elif reconstructed_count == len(feature_rows):
        rank_basis = "historical_reconstruction_current_ranker_code"
    else:
        rank_basis = "mixed_or_unknown"
    return {
        "candidateCount": len(items),
        "featureDiagnosedCount": len(feature_rows),
        "diagnosticCoveragePct": round(100 * len(feature_rows) / max(1, len(items)), 2),
        "rankComparability": {
            "basis": rank_basis,
            "exactComparableCount": comparable_count,
            "historicallyReconstructedCount": reconstructed_count,
        },
        "medianFeatureValues": medians,
        "medianFullUniverseRanks": rank_medians,
        "diagnosisStatusCounts": status_counts,
    }


def _price_records(prices: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert verified normalized price rows without dropping required OHLC fields."""
    records: list[dict[str, Any]] = []
    for row in prices.itertuples(index=False):
        records.append({
            "date": str(row.DATE),
            "symbol": str(row.SYMBOL).upper(),
            "series": str(row.SERIES).upper(),
            "isin": "" if pd.isna(row.ISIN) else str(row.ISIN).upper(),
            "marketCapClass": str(row.MARKET_CAP_CLASS),
            "pitEligible": bool(row.PIT_ELIGIBLE),
            "open": None if pd.isna(row.OPEN_PRICE) else float(row.OPEN_PRICE),
            "close": None if pd.isna(row.CLOSE_PRICE) else float(row.CLOSE_PRICE),
        })
    return records


def analyze_session(
    forecast_date: str,
    target_date: str,
    rows: list[dict[str, Any]],
    shadow: dict[str, Any],
    top_n: int = 20,
) -> dict[str, Any]:
    """Analyze next-session winners/losers against a frozen prior-session rank file."""
    eligible = {
        (r["symbol"], r["series"], r["isin"]): r
        for r in rows
        if r.get("pitEligible") and r.get("marketCapClass") in {"Small Cap", "Mid Cap"}
        and r.get("series") == "EQ" and r.get("close") is not None and r["close"] > 0
    }
    prior = {
        (r["symbol"], r["series"], r["isin"]): r
        for r in rows if r.get("date") == forecast_date and r.get("pitEligible")
        and r.get("marketCapClass") in {"Small Cap", "Mid Cap"}
        and r.get("series") == "EQ" and r.get("close") is not None and r["close"] > 0
    }
    target = {
        (r["symbol"], r["series"], r["isin"]): r
        for r in rows if r.get("date") == target_date and r.get("pitEligible")
        and r.get("marketCapClass") in {"Small Cap", "Mid Cap"}
        and r.get("series") == "EQ" and r.get("close") is not None and r["close"] > 0
    }
    returns = []
    for key, start in prior.items():
        end_row = target.get(key)
        if (
            end_row and start.get("close") is not None and start["close"] > 0
            and end_row.get("open") is not None and end_row["open"] > 0
            and end_row.get("close") is not None and end_row["close"] > 0
        ):
            returns.append({
                "symbol": key[0], "series": key[1], "isin": key[2],
                "marketCapClass": start["marketCapClass"],
                "forecastClose": start["close"],
                "actualOpen": end_row["open"], "actualClose": end_row["close"],
                "overnightGapPct": (end_row["open"] / start["close"] - 1.0) * 100.0,
                "closeToCloseReturnPct": (end_row["close"] / start["close"] - 1.0) * 100.0,
                "returnPct": (end_row["close"] / end_row["open"] - 1.0) * 100.0,
            })
    gainers = sorted(returns, key=lambda x: x["returnPct"], reverse=True)[:top_n]
    losers = sorted(returns, key=lambda x: x["returnPct"])[:top_n]
    ranked = _rank_rows(shadow)
    models = MODELS
    if shadow.get("rankingAlgorithmVersion") == "athena-v3.1":
        models = ("V2", "V3.1", "Precision-first v3.1", "Mean-rank consensus",
                  "RRF Top-5", "Raw RRF Discovery", "Entry Opportunity V2")
    rank_maps = {
        model: {(x["symbol"], x["series"], x["isin"]): x["rank"] for x in ranked.get(model, [])}
        for model in models
    }
    # Full-universe feature snapshots make missed-winner diagnosis possible
    # without pretending that a Top-50-only archive explains excluded names.
    feature_by_key = {}
    for row in shadow.get("featureUniverse", []):
        if not isinstance(row, dict):
            continue
        key = (
            str(row.get("SYMBOL", "")).upper(),
            str(row.get("SERIES", "")).upper(),
            str(row.get("ISIN", "")).upper(),
        )
        if all(key):
            feature_by_key[key] = row

    def annotate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result = []
        for item in items:
            key = (item["symbol"], item["series"], item["isin"])
            ranks = {model: rank_maps.get(model, {}).get(key) for model in models}
            feature_row = feature_by_key.get(key)
            item = dict(item)
            item["modelRanks"] = ranks
            item["missedByAllPublishedLists"] = all(value is None for value in ranks.values())
            if feature_row is not None:
                feature_meta = shadow.get("_featureUniverseMeta", {})
                rank_comparable = (
                    isinstance(feature_meta, dict)
                    and feature_meta.get("rankComparableToPublished") is True
                )
                item["rankComparableToPublished"] = rank_comparable
                item["rankSource"] = (
                    feature_meta.get("rankSource") if isinstance(feature_meta, dict) else None
                )
                v3_name = "V3.1" if shadow.get("rankingAlgorithmVersion") == "athena-v3.1" else "V3"
                precision_name = (
                    "Precision-first v3.1"
                    if shadow.get("rankingAlgorithmVersion") == "athena-v3.1"
                    else "Precision-first"
                )
                full_ranks = {
                    v3_name: feature_row.get("V3_RANK"),
                    precision_name: feature_row.get("PRECISION_RANK"),
                }
                item["fullUniverseRanks"] = full_ranks
                item["featureSnapshot"] = {
                    name: feature_row.get(name) for name in (
                        "RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20",
                        "BREAK20", "CLOSE_LOCATION", "VOL_NORM_MOM",
                        "VOLATILITY20", "V3_FEATURE_COVERAGE",
                        "V3_MISSING_FEATURES", "PRECISION_FEATURE_COVERAGE",
                        "PRECISION_MISSING_FEATURES",
                    )
                }
                consistency = {}
                for model, full_rank in full_ranks.items():
                    published_rank = ranks.get(model)
                    if not rank_comparable:
                        consistency[model] = "not_comparable_historical_reconstruction"
                    elif isinstance(published_rank, (int, float)) and isinstance(full_rank, (int, float)):
                        consistency[model] = "rank_match" if published_rank == full_rank else "rank_mismatch"
                    elif published_rank is None and isinstance(full_rank, (int, float)) and full_rank <= 50:
                        consistency[model] = "published_rank_missing_despite_full_rank_top50"
                    else:
                        consistency[model] = "not_comparable"
                item["fullUniverseRankConsistency"] = consistency
                numeric_ranks = [
                    value for value in full_ranks.values()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                ]
                historical_reconstruction = (
                    item["rankSource"] == "historical_reconstruction_current_ranker_code"
                )
                if not item["missedByAllPublishedLists"]:
                    item["diagnosisStatus"] = "ranked_by_at_least_one_model"
                elif len(numeric_ranks) == len(full_ranks) and all(value > 50 for value in numeric_ranks):
                    item["diagnosisStatus"] = (
                        "full_universe_ranked_but_outside_top50" if rank_comparable
                        else "reconstructed_ranked_outside_top50" if historical_reconstruction
                        else "rank_snapshot_not_comparable"
                    )
                elif any(value <= 50 for value in numeric_ranks):
                    item["diagnosisStatus"] = (
                        "full_universe_rank_archive_inconsistent" if rank_comparable
                        else "reconstructed_rank_top50_not_published" if historical_reconstruction
                        else "rank_snapshot_not_comparable"
                    )
                else:
                    item["diagnosisStatus"] = "full_universe_rank_incomplete"
            else:
                item["fullUniverseRanks"] = None
                item["featureSnapshot"] = None
                item["diagnosisStatus"] = (
                    "ranked_by_at_least_one_model" if not item["missedByAllPublishedLists"]
                    else "missed_rank_root_cause_pending_feature_archive"
                )
            result.append(item)
        return result
    annotated_gainers = annotate(gainers)
    annotated_losers = annotate(losers)
    return {
        "schemaVersion": 2,
        "rankingAlgorithmVersion": shadow.get("rankingAlgorithmVersion", "legacy-v3.0"),
        "forecastDate": forecast_date,
        "actualSession": target_date,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "status": "available" if returns else "no_matched_pit_outcomes",
        "universe": {
            "eligibleForecastSessionRows": len(prior),
            "matchedTargetSessionRows": len(returns),
            "coveragePct": round(100 * len(returns) / max(1, len(prior)), 2),
            "eligibility": "Small/Mid Cap main-board EQ with conservative PIT AMFI mapping and exact ISIN",
        },
        "actualTopGainers": annotated_gainers,
        "actualTopLosers": annotated_losers,
        "gainerFeatureDiagnostics": summarize_feature_diagnostics(annotated_gainers),
        "loserFeatureDiagnostics": summarize_feature_diagnostics(annotated_losers),
        "missedTopGainersCount": sum(x["missedByAllPublishedLists"] for x in annotated_gainers),
        "modelsCompared": list(models),
        "limitations": [
            "Primary actual-mover return is target-session open-to-close; the prior-close overnight gap is reported separately.",
            "Open-to-close returns are gross of execution costs; overnight gap is excluded from the primary return.",
            "Only securities eligible in the prior-session point-in-time Small/Mid-cap EQ universe are compared.",
            "Historical full-universe ranks reconstructed from verified price history use the current ranker implementation and are not directly comparable to the original published rank snapshots; their feature values remain point-in-time and auditable.",
            "No retraining, weight change, or model promotion is performed by this report.",
            "Raw RRF Discovery and Entry Opportunity V2 are compared only when the exact-date immutable ranking sidecar exists; older sessions are not reconstructed with current scoring code.",
        ],
    }


def build(root: Path = ROOT, top_n: int = 20) -> dict[str, Any]:
    root = Path(root).resolve()
    prices, sessions, source_meta = load_verified_prices(root)
    rows = _price_records(prices)
    output = root / "data" / "opportunity_intelligence" / "daily"
    output.mkdir(parents=True, exist_ok=True)
    reports = []
    for index in range(1, len(sessions)):
        forecast_date, target_date = sessions[index - 1], sessions[index]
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
        feature_suffix = "-v3.1" if ranking_version == "athena-v3.1" else ""
        feature_path = (
            root / "data" / "shadow" / "features" / "daily"
            / f"{forecast_date}{feature_suffix}.json"
        )
        if feature_path.is_file():
            shadow = attach_feature_sidecar(shadow, _json(feature_path), forecast_date)
        report = analyze_session(forecast_date, target_date, rows, shadow, top_n)
        report["rankingAlgorithmVersion"] = ranking_version
        destination = output / f"{target_date}{feature_suffix}.json"
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        reports.append(report)
    latest = max(reports, key=lambda x: x["actualSession"]) if reports else None
    result = {
        "schemaVersion": 1,
        "status": "available" if latest else "no_frozen_prior_session_forecast",
        "latest": latest,
        "sessionsAnalyzed": len(reports),
        "source": "verified NSE EQ Bhavcopy + conservative point-in-time AMFI reconstruction",
        "sourceData": {
            "firstVerifiedSession": source_meta["first_session"],
            "latestVerifiedSession": source_meta["latest_session"],
        },
    }
    (root / "data" / "opportunity_intelligence" / "current.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    report = build()
    print(json.dumps({
        "status": report["status"],
        "sessionsAnalyzed": report["sessionsAnalyzed"],
        "latestActualSession": (report.get("latest") or {}).get("actualSession"),
        "missedTopGainers": (report.get("latest") or {}).get("missedTopGainersCount"),
    }, indent=2))
