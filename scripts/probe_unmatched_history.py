#!/usr/bin/env python3
"""Probe every currently unresolved PIT Small/Mid ISIN before private ingestion."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from check_upstox_auth import (
    unresolved_isins_from_manifest,
    probe_unmatched_amfi_isins,
)

ROOT = Path(__file__).resolve().parents[1]
APP_URL = os.environ.get(
    "ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com"
).rstrip("/")
TOKEN = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "").strip()
OUT = ROOT / "build" / "athena-audit" / "historical_isin_probe.json"
TIMEOUT = (15, 90)
PROBE_LIMIT = 1000


def main() -> int:
    try:
        if not TOKEN:
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN is missing.")
        session = requests.Session()
        response = session.get(
            APP_URL + "/api/internal/upstox/sync-state",
            headers={
                "Authorization": "Bearer " + TOKEN,
                "Accept": "application/json",
            },
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        corpus = payload.get("corpus") or {}
        manifest = corpus.get("manifest") or {}
        unresolved = unresolved_isins_from_manifest(manifest)
        corpus_status = str(corpus.get("status") or "")
        if corpus_status in {"partial", "incomplete"} and not unresolved:
            raise RuntimeError(
                "Private corpus is partial but its manifest has no unresolved ISIN lists."
            )

        today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
        result = probe_unmatched_amfi_isins(
            session,
            TOKEN,
            today,
            probe_limit=PROBE_LIMIT,
            unresolved_isins=unresolved,
        )
        if result.get("unprobed_candidates", 0) > 0:
            raise RuntimeError(
                "Historical ISIN probe limit left unresolved candidates unchecked."
            )
        if result.get("unresolved_isins_without_probeable_symbol", 0) > 0:
            raise RuntimeError(
                "Some unresolved ISINs have no current NSE symbol to construct a provider key."
            )

        document = {
            "status": "success",
            "generated_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(),
            "corpus_status": corpus_status,
            "source_run_id": corpus.get("latestRunId") or corpus.get("latest_run_id"),
            "probe": {
                key: value for key, value in result.items() if key != "results"
            },
            "results": result.get("results", []),
        }
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(document, indent=2), encoding="utf-8")
        print(json.dumps({
            "status": "success",
            "targeted_unresolved_isins": result.get("targeted_unresolved_isins"),
            "probeable_candidates": result.get("candidate_isins"),
            "probed_candidates": result.get("probed_candidates"),
            "unprobed_candidates": result.get("unprobed_candidates"),
            "history_available": result.get("history_available"),
            "empty_history": result.get("empty_history"),
            "rejected_or_failed": result.get("rejected_or_failed"),
            "provider_error_code_counts": result.get("provider_error_code_counts"),
            "unresolved_isins_now_in_current_master": result.get(
                "unresolved_isins_now_in_current_master"
            ),
            "unresolved_isins_without_probeable_symbol": result.get(
                "unresolved_isins_without_probeable_symbol"
            ),
        }, indent=2))
        return 0
    except Exception as exc:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "status": "probe_failed",
            "error_type": type(exc).__name__,
            "error_detail": str(exc)[:300],
            "results": [],
        }
        OUT.write_text(json.dumps(document, indent=2), encoding="utf-8")
        print(json.dumps({
            "status": "probe_failed",
            "error_type": type(exc).__name__,
            "error_detail": str(exc)[:300],
        }, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
