#!/usr/bin/env python3
"""Create independent daily V2/V3 shadow rankings from the verified dashboard snapshot."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from prediction_engine_v3 import add_prediction_features, rank_precision_first, rank_v3
from shadow_session_guard import is_recent_verified_session

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_DATA = ROOT / "dashboard" / "dashboard_data.json"
SHADOW = ROOT / "data" / "shadow"
IST = ZoneInfo("Asia/Kolkata")
RANKING_ALGORITHM_VERSION = "athena-v3.1"
RANKING_ARCHIVE_SUFFIX = "v3.1"


def shadow_archive_path(as_of: str, root: Path = ROOT) -> Path:
    return Path(root) / "data" / "shadow" / "daily" / f"{as_of}-{RANKING_ARCHIVE_SUFFIX}.json"


def shadow_feature_archive_path(as_of: str, root: Path = ROOT) -> Path:
    return Path(root) / "data" / "shadow" / "features" / "daily" / f"{as_of}-{RANKING_ARCHIVE_SUFFIX}.json"



def parse_binary_feature(value):
    """Preserve missing/unknown breakout values instead of truthifying them."""
    if value is None or pd.isna(value):
        return float("nan")
    if isinstance(value, bool):
        return float(value)
    token = str(value).strip().lower()
    if token in {"1", "true", "yes", "y"}:
        return 1.0
    if token in {"0", "false", "no", "n"}:
        return 0.0
    try:
        numeric = float(token)
    except (TypeError, ValueError, OverflowError):
        return float("nan")
    return numeric if numeric in (0.0, 1.0) else float("nan")


def json_safe(value):
    """Convert pandas/numpy scalars and nested containers to strict JSON values."""
    if value is None:
        return None
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    try:
        missing = pd.isna(value)
        if getattr(missing, "ndim", 0) == 0 and bool(missing):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            return json_safe(value.item())
        except (TypeError, ValueError):
            pass
    return value


def json_safe_rows(frame: pd.DataFrame) -> list[dict]:
    return [
        {str(key): json_safe(value) for key, value in row.items()}
        for row in frame.to_dict("records")
    ]


FEATURE_UNIVERSE_COLUMNS = [
    "SYMBOL", "SERIES", "ISIN", "MARKET_CAP_CLASS", "ASSET_CLASS",
    "RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20", "BREAK20",
    "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE",
    "VOLATILITY20", "ACCELERATION", "CLOSE_LOCATION", "VOL_NORM_MOM",
    "RADAR_SCORE", "V3_SCORE", "V3_RANK", "V3_FEATURE_COVERAGE",
    "V3_MISSING_FEATURES", "V3_COVERAGE_GATE_PASSED", "PRECISION_SCORE", "PRECISION_RANK",
    "PRECISION_EVIDENCE_FAMILIES", "PRECISION_FEATURE_COVERAGE", "PRECISION_COVERAGE_GATE_PASSED",
    "PRECISION_MISSING_FEATURES",
]


def build_feature_universe(ranked: pd.DataFrame, precision_ranked: pd.DataFrame) -> list[dict]:
    """Persist point-in-time features and full-universe ranks for later error analysis.

    Top-50-only archives cannot explain why a real market winner was missed.
    Keep the complete eligible cross-section, with the exact feature snapshot
    used for ranking, so missed winners/avoided losers can be diagnosed without
    reconstructing today's features from future data.
    """
    precision_fields = [
        "PRECISION_SCORE", "PRECISION_RANK", "PRECISION_EVIDENCE_FAMILIES",
        "PRECISION_FEATURE_COVERAGE", "PRECISION_COVERAGE_GATE_PASSED", "PRECISION_MISSING_FEATURES",
    ]
    ranked_fields = [column for column in FEATURE_UNIVERSE_COLUMNS if column not in precision_fields]
    missing = [column for column in ranked_fields if column not in ranked]
    missing_precision = [column for column in precision_fields if column not in precision_ranked]
    if missing or missing_precision:
        raise RuntimeError(
            "Cannot archive complete feature universe; missing ranked fields: "
            + ", ".join(missing + missing_precision)
        )
    combined = ranked.join(precision_ranked[precision_fields], how="left")
    if len(combined) != len(ranked):
        raise RuntimeError("Feature-universe join changed the eligible cross-section row count")
    return json_safe_rows(combined[FEATURE_UNIVERSE_COLUMNS])


def main() -> int:
    now = datetime.now(IST)
    today = now.date()
    # workflow_run may execute after midnight or on weekends. Rank the latest
    # verified exchange session regardless of the host weekday; the freshness
    # gate below prevents replaying stale snapshots after holidays/failed refreshes.
    if not DASHBOARD_DATA.exists():
        print(json.dumps({"status": "blocked", "reason": "verified dashboard snapshot missing"}))
        return 2
    payload = json.loads(DASHBOARD_DATA.read_text(encoding="utf-8"))
    as_of = str(payload.get("summary", {}).get("latest") or "")
    try:
        session_date = date.fromisoformat(as_of)
    except ValueError:
        raise RuntimeError("Dashboard summary.latest is missing or is not an ISO exchange date")
    session_age_days = (today - session_date).days
    # Rank the latest verified completed session rather than requiring today's date.
    # The four-day window covers a normal Friday-to-Monday gap but rejects stale weeks.
    if not is_recent_verified_session(today, session_date, maximum_age_days=4):
        print(json.dumps({
            "status": "blocked",
            "reason": "latest verified NSE session is future-dated or stale",
            "today": today.isoformat(), "latest_verified_session": as_of,
            "session_age_days": session_age_days,
        }))
        return 2

    rows = payload.get("radar", [])
    if not rows:
        raise RuntimeError("Verified dashboard snapshot has no eligible Radar cross-section")
    frame = pd.DataFrame(rows)
    required = {"symbol", "series", "isin", "marketCapClass", "assetClass",
                "ret1", "ret5", "ret20", "relVol", "relTurn", "breakout", "score"}
    missing = required - set(frame.columns)
    if missing:
        raise RuntimeError("Dashboard Radar schema missing: " + ", ".join(sorted(missing)))
    # Dashboard values are percentages; convert to decimal returns for V3.
    for source, target in (("ret1", "RET1"), ("ret5", "RET5"), ("ret20", "RET20")):
        frame[target] = pd.to_numeric(frame[source], errors="coerce") / 100.0
    frame["REL_VOL20"] = pd.to_numeric(frame["relVol"], errors="coerce")
    frame["REL_TURN20"] = pd.to_numeric(frame["relTurn"], errors="coerce")
    frame["BREAK20"] = frame["breakout"].map(parse_binary_feature)
    frame["OPEN_PRICE"] = pd.to_numeric(frame.get("open"), errors="coerce")
    frame["HIGH_PRICE"] = pd.to_numeric(frame.get("high"), errors="coerce")
    frame["LOW_PRICE"] = pd.to_numeric(frame.get("low"), errors="coerce")
    frame["CLOSE_PRICE"] = pd.to_numeric(frame["close"], errors="coerce")
    frame["VOLATILITY20"] = pd.to_numeric(frame.get("volatility20"), errors="coerce")
    frame["RADAR_SCORE"] = pd.to_numeric(frame["score"], errors="coerce")
    frame["DATE"] = pd.Timestamp(as_of)
    frame["SYMBOL"] = frame["symbol"].astype(str).str.upper()
    frame["SERIES"] = frame["series"].astype(str).str.upper()
    frame["ISIN"] = frame["isin"].astype(str).str.upper()
    frame["MARKET_CAP_CLASS"] = frame["marketCapClass"].astype(str)
    frame["ASSET_CLASS"] = frame["assetClass"].astype(str)
    featured = add_prediction_features(frame)
    ranked = rank_v3(featured)
    precision_ranked = rank_precision_first(featured, min_families=2)
    v3_columns = ["SYMBOL", "SERIES", "ISIN", "MARKET_CAP_CLASS", "V3_RANK", "V3_SCORE",
                  "V3_FEATURE_COVERAGE", "V3_COVERAGE_GATE_PASSED", "V3_MISSING_FEATURES", "ACCELERATION",
                  "REL_VOL20", "REL_TURN20", "RET1", "RET5", "RET20", "BREAK20",
                  "CLOSE_LOCATION", "VOL_NORM_MOM", "VOLATILITY20", "RADAR_SCORE"]
    v3_rows = json_safe_rows(
        ranked.dropna(subset=["V3_SCORE"]).head(50)[v3_columns]
    )
    precision_columns = ["SYMBOL", "SERIES", "ISIN", "MARKET_CAP_CLASS",
                         "PRECISION_RANK", "PRECISION_SCORE",
                         "PRECISION_EVIDENCE_FAMILIES", "PRECISION_FEATURE_COVERAGE", "PRECISION_COVERAGE_GATE_PASSED",
                         "PRECISION_MISSING_FEATURES", "RET1", "RET5", "RET20",
                         "REL_VOL20", "REL_TURN20", "BREAK20", "CLOSE_LOCATION",
                         "VOL_NORM_MOM", "VOLATILITY20"]
    precision_candidates = precision_ranked.dropna(subset=["PRECISION_SCORE"]).head(50)
    precision_rows = json_safe_rows(precision_candidates[precision_columns])
    feature_universe = build_feature_universe(ranked, precision_ranked)
    # V2 control candidates come from its actual independent discovery-ensemble
    # output, not from the dashboard's separate legacy weighted Radar score.
    v2_source = pd.DataFrame(payload.get("suggestions", []))
    v2_rows = []
    if not v2_source.empty:
        score_col = "ensembleScore" if "ensembleScore" in v2_source else "score"
        v2_source["__V2_SCORE"] = pd.to_numeric(v2_source.get(score_col), errors="coerce")
        v2_source = v2_source.sort_values(["__V2_SCORE", "symbol"], ascending=[False, True]).head(50)
        for rank, item in enumerate(v2_source.to_dict("records"), start=1):
            v2_rows.append({
                "rank": rank, "symbol": str(item.get("symbol", "")),
                "series": str(item.get("series", "")), "isin": str(item.get("isin", "")),
                "marketCapClass": str(item.get("marketCapClass", "")),
                "v2DiscoveryScore": None if pd.isna(item.get("__V2_SCORE")) else float(item["__V2_SCORE"]),
                "evidenceAgents": item.get("evidenceAgents", []),
                "evidenceFamilies": item.get("evidenceFamilies", []),
                "candidateTier": item.get("candidateTier", ""),
            })
    result = {
        "schemaVersion": 2,
        "rankingAlgorithmVersion": RANKING_ALGORITHM_VERSION,
        "featureCoveragePolicy": {
            "v3MinimumCoverage": 0.75,
            "precisionFirstMinimumCoverage": 0.75,
            "coverageDenominator": "8 point-in-time features",
            "lowCoverageRows": "retained in full-universe audit with null score/rank; excluded from top-50 rankers",
        },
        "status": "shadow_rankings_only",
        "asOf": as_of,
        "createdAt": now.isoformat(),
        "control": "Athena 2.0 existing RADAR_SCORE ranking",
        "challenger": "Athena 3.0 independent feature-percentile ranking",
        "targetSession": None,
        "sessionAgeCalendarDays": session_age_days,
        "predictedReturns": False,
        "probabilities": False,
        "historicalValidation": "blocked_pending_audited_point_in_time_amfi_and_isin_history",
        "universe": {
            "source": "verified dashboard current AMFI/ISIN-gated Radar",
            "rows": int(len(frame)),
            "categories": sorted(frame["MARKET_CAP_CLASS"].dropna().unique().tolist()),
            "series": sorted(frame["SERIES"].dropna().unique().tolist()),
        },
        "v2Top50": v2_rows,
        "v3Top50": v3_rows,
        "precisionFirstTop50": precision_rows,
        "featureUniverse": feature_universe,
        "featureUniverseRows": len(feature_universe),
        "featureUniversePurpose": "Frozen point-in-time cross-section for missed-winner and false-positive diagnostics; not used as a future-data training label.",
        "precisionObjective": "Evidence-family consensus ranking; minimum two of momentum, participation, structure plus at least 75% coverage of the eight-feature entry set; heuristic only, not fitted or calibrated.",
        "limitations": [
            "Daily ranking comparison only; no next-session return prediction.",
            "Precision-first list is an untrained heuristic challenger and must be evaluated chronologically before promotion.",
            "V3 score is a research ranking, not a probability or expected return.",
            "Historical category-specific validation is disabled until point-in-time AMFI and ISIN membership is audited.",
            "Spread, depth, order flow, price-band headroom and execution feasibility are not inferred from daily OHLCV.",
        ],
    }
    # Keep the original shadow ranking archive immutable, but write the
    # full-universe feature snapshot to a separate immutable sidecar. This also
    # backfills the sidecar when a pre-upgrade daily archive already exists.
    feature_dir = SHADOW / "features" / "daily"
    feature_dir.mkdir(parents=True, exist_ok=True)
    feature_path = shadow_feature_archive_path(as_of)
    feature_payload = {
        "schemaVersion": 2,
        "asOf": as_of,
        "rankingAlgorithmVersion": RANKING_ALGORITHM_VERSION,
        "createdAt": now.isoformat(),
        "rowCount": len(feature_universe),
        "source": "same verified point-in-time dashboard cross-section used by V3 and Precision-first",
        "rankSource": "same_run_frozen_ranked_cross_section",
        "rankComparableToPublished": True,
        "rows": feature_universe,
    }
    if feature_path.exists():
        frozen_features = json.loads(feature_path.read_text(encoding="utf-8"))
        if (
            frozen_features.get("asOf") != as_of
            or frozen_features.get("rankingAlgorithmVersion") != RANKING_ALGORITHM_VERSION
            or not isinstance(frozen_features.get("rows"), list)
        ):
            raise ValueError("Existing feature sidecar is invalid or has a mismatched session date")
        if len(frozen_features["rows"]) != int(frozen_features.get("rowCount", -1)):
            raise ValueError("Existing feature sidecar row count does not match its payload")
        feature_archive_status = "preserved_existing_immutable_feature_archive"
    else:
        feature_tmp = feature_path.with_suffix(".json.tmp")
        feature_tmp.write_text(
            json.dumps(feature_payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        feature_tmp.replace(feature_path)
        feature_archive_status = "created_immutable_feature_sidecar"

    dated = shadow_archive_path(as_of)
    dated.parent.mkdir(parents=True, exist_ok=True)
    if dated.exists():
        # Multiple successful upstream runs can fire workflow_run more than
        # once per session. Preserve the first frozen archive and make retries
        # idempotent by restoring the current pointer from that archive.
        frozen_text = dated.read_text(encoding="utf-8")
        frozen = json.loads(frozen_text)
        if (
            frozen.get("asOf") != as_of
            or frozen.get("rankingAlgorithmVersion") != RANKING_ALGORITHM_VERSION
        ):
            raise ValueError("Existing versioned shadow archive has a mismatched session or algorithm version")
        (SHADOW / "current.json").write_text(frozen_text, encoding="utf-8")
        print(json.dumps({
            "status": "archive_already_frozen",
            "asOf": as_of,
            "archive": str(dated.relative_to(ROOT)),
            "featureArchive": str(feature_path.relative_to(ROOT)),
            "featureArchiveStatus": feature_archive_status,
            "featureUniverseRows": len(feature_universe),
            "message": "Immutable daily archive preserved; full-universe feature sidecar backfilled or preserved.",
        }))
        return 0
    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    dated.write_text(text, encoding="utf-8")
    (SHADOW / "current.json").write_text(text, encoding="utf-8")
    print(json.dumps({
        "status": "created", "asOf": as_of, "v2Candidates": len(v2_rows),
        "v3Candidates": len(v3_rows), "archive": str(dated.relative_to(ROOT)),
        "featureArchive": str(feature_path.relative_to(ROOT)),
        "featureArchiveStatus": feature_archive_status,
        "featureUniverseRows": len(feature_universe),
        "historicalValidation": result["historicalValidation"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
