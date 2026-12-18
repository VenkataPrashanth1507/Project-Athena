#!/usr/bin/env python3
"""Train and publish Athena's private Upstox intraday research ranking."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from upstox_intraday_research_model import (  # noqa: E402
    ResearchPolicy, validate_panel, walk_forward_validate, fit_latest_ranker,
)

OUT = ROOT / "build" / "athena-audit"
PANEL = OUT / "price_panel_audit.parquet"
MANIFEST = OUT / "upstox_panel_manifest.json"
REPORT = OUT / "model_training_report.json"
APP_URL = os.getenv("ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com").rstrip("/")
TOKEN = os.getenv("UPSTOX_ANALYTICS_TOKEN", "").strip()


def publish_private(report: dict) -> None:
    if not TOKEN or not APP_URL.startswith("https://"):
        raise RuntimeError("Private Upstox research-report publishing requires the configured token and HTTPS dashboard URL.")
    endpoint = APP_URL + "/api/internal/upstox/research-report"
    last_status = None
    for attempt in range(24):
        try:
            response = requests.post(
                endpoint,
                headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
                json=report,
                timeout=(15, 45),
            )
            if response.status_code == 200:
                payload = response.json()
                if payload.get("status") == "stored":
                    return
                last_status = "invalid_store_response"
            elif response.status_code in (404, 502, 503, 504):
                last_status = "HTTP_" + str(response.status_code)
            else:
                raise RuntimeError("Private dashboard rejected the research report (HTTP " + str(response.status_code) + ").")
        except requests.RequestException as exc:
            last_status = type(exc).__name__
        if attempt < 23:
            time.sleep(min(30, 5 + attempt * 2))
    raise RuntimeError("Private research report could not be stored in Neon (" + str(last_status) + ").")


def main() -> int:
    if not PANEL.is_file() or not MANIFEST.is_file():
        raise RuntimeError("The audited private Upstox panel or its manifest is missing.")
    panel = pd.read_parquet(PANEL)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    data = validate_panel(panel)
    policy = ResearchPolicy()
    walk = walk_forward_validate(data, policy)
    latest = fit_latest_ranker(data, policy)
    matched = int(manifest.get("corpus_matched_instruments") or 0)
    processed = int(manifest.get("corpus_processed_instruments") or 0)
    missing = int(manifest.get("corpus_missing_instruments") or 0)
    coverage = (processed / matched * 100.0) if matched else 0.0
    if manifest.get("training_use_verified") is not True:
        raise RuntimeError("The Upstox private individual research-use confirmation is not active.")
    if coverage < 80.0:
        raise RuntimeError("The mapped Upstox point-in-time Small/Mid cohort is below the 80% coverage floor.")
    if walk.get("status") != "evaluated" or int(walk.get("test_sessions") or 0) < 60:
        raise RuntimeError("Chronological walk-forward did not produce at least 60 scored test sessions.")
    if latest.get("status") != "research_rank_only" or len(latest.get("candidates") or []) != 5:
        raise RuntimeError("The fitted Upstox ranker did not produce five current research candidates.")

    report = {
        "schemaVersion": 1,
        "status": "research_rank_only",
        "model": "Athena Upstox Intraday Ensemble v1",
        "provider": "UPSTOX_HISTORICAL_CANDLE_V3",
        "updatedAt": pd.Timestamp.now(tz="UTC").isoformat(),
        "forecastDate": latest["forecast_date"],
        "trainingStarted": True,
        "trainingRows": latest["training_rows"],
        "trainingSessions": latest["training_sessions"],
        "walkForward": walk,
        "topCandidates": latest["candidates"],
        "universeCoverage": {
            "status": "mapped_upstox_pit_cohort",
            "matchedInstruments": matched,
            "processedInstruments": processed,
            "unresolvedInstruments": missing,
            "coveragePct": round(coverage, 2),
            "scope": "Mapped Upstox Historical Candle V3 instruments with verified per-session AMFI Small/Mid membership; this is not the full exchange universe.",
        },
        "target": "Next-session open-to-close return, measured within that same session.",
        "featureBasis": "Split-invariant same-session OHLC ratios and turnover features; no cross-session raw-price features.",
        "corporateActionAdjustmentRequired": False,
        "corporateActionRationale": "The model neither trains on close-to-close returns nor compares absolute prices across sessions. Same-session open/close and range ratios are invariant to a share-unit change applied to all prices in that session.",
        "grossPerformanceOnly": True,
        "probabilitiesAllowed": False,
        "predictedReturnsAllowed": False,
        "expectedReturnsAllowed": False,
        "paperTradeAdmissions": 0,
        "releaseReady": False,
        "notes": [
            "Rank-only research output; rankScore is an ensemble percentile rank, not a probability or confidence estimate.",
            "Historical walk-forward outcomes are gross and exclude all execution costs.",
            "This output does not establish entry execution quality or authorize paper/live orders.",
        ],
    }
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    publish_private(report)
    # Never print candidate names, scores, prices, raw data or token to public CI logs.
    print(json.dumps({
        "status": report["status"],
        "provider": report["provider"],
        "forecast_date": report["forecastDate"],
        "training_started": report["trainingStarted"],
        "training_rows": report["trainingRows"],
        "training_sessions": report["trainingSessions"],
        "walk_forward_test_sessions": walk["test_sessions"],
        "candidate_count": len(report["topCandidates"]),
        "universe_coverage_pct": report["universeCoverage"]["coveragePct"],
        "probabilities_allowed": False,
        "predicted_returns_allowed": False,
        "paper_trade_admissions": 0,
        "private_neon_report_stored": True,
    }, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({
            "status": "research_training_failed",
            "error_type": type(exc).__name__,
            "error": str(exc)[:240],
            "private_data_exposed": False,
        }))
        raise SystemExit(1)
