#!/usr/bin/env python3
"""Probe every currently unresolved PIT Small/Mid ISIN before private ingestion."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta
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


CACHE_TTL = timedelta(days=30)


def load_recent_conclusive_rejections(
    payload: dict, now: datetime | None = None
) -> dict[str, dict]:
    """Reuse only recent definitive invalid-instrument-key results.

    A transient provider error, empty history, a positive history result, an
    invalid report or an expired cache is always probed again.
    """
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return {}
    generated_at = payload.get("generated_at")
    try:
        checked = datetime.fromisoformat(str(generated_at))
    except (TypeError, ValueError):
        return {}
    if checked.tzinfo is None:
        return {}
    current = now or datetime.now(ZoneInfo("Asia/Kolkata"))
    age = current - checked.astimezone(current.tzinfo)
    if age < timedelta(0) or age > CACHE_TTL:
        return {}
    cached = {}
    for row in payload.get("results", []):
        if not isinstance(row, dict):
            continue
        isin = str(row.get("isin") or "").strip().upper()
        if (
            len(isin) == 12
            and isin.startswith("INE")
            and row.get("status") == "http_400"
            and row.get("provider_error_code") == "UDAPI100011"
        ):
            cached[isin] = {
                "status": "http_400",
                "provider_error_code": "UDAPI100011",
            }
    return cached


def fetch_private_sync_state(
    session: requests.Session,
    attempts: int = 15,
    sleep_fn=time.sleep,
) -> dict:
    """Wait through transient Render restarts before reading the private corpus state."""
    headers = {
        "Authorization": "Bearer " + TOKEN,
        "Accept": "application/json",
    }
    last_error = "The private Upstox sync-state route did not respond."
    for attempt in range(attempts):
        try:
            response = session.get(
                APP_URL + "/api/internal/upstox/sync-state",
                headers=headers,
                timeout=TIMEOUT,
            )
            if response.status_code in {502, 503, 504}:
                last_error = "HTTP " + str(response.status_code)
            else:
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise RuntimeError("The private Upstox sync-state response is not a JSON object.")
                return payload
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = type(exc).__name__ + ": " + str(exc)[:160]
        if attempt + 1 < attempts:
            sleep_fn(min(20, 3 + attempt * 2))
    raise RuntimeError(
        "The private Athena API did not become ready after "
        + str(attempts) + " attempts: " + last_error
    )


def main() -> int:
    try:
        if not TOKEN:
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN is missing.")
        session = requests.Session()
        payload = fetch_private_sync_state(session)
        corpus = payload.get("corpus") or {}
        manifest = corpus.get("manifest") or {}
        unresolved = unresolved_isins_from_manifest(manifest)
        corpus_status = str(corpus.get("status") or "")
        if corpus_status in {"partial", "incomplete"} and not unresolved:
            raise RuntimeError(
                "Private corpus is partial but its manifest has no unresolved ISIN lists."
            )

        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        today = now.date().isoformat()
        previous_probe = {}
        if OUT.is_file():
            try:
                previous_probe = json.loads(OUT.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                previous_probe = {}
        cached_rejections = load_recent_conclusive_rejections(previous_probe, now)
        result = probe_unmatched_amfi_isins(
            session,
            TOKEN,
            today,
            probe_limit=PROBE_LIMIT,
            unresolved_isins=unresolved,
            cached_unsupported_results=cached_rejections,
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
            "api_requests": result.get("api_requests"),
            "cached_results_reused": result.get("cached_results_reused"),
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
