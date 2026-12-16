#!/usr/bin/env python3
"""Validate private Upstox equity-history and corporate-action API access."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

BASE = "https://api.upstox.com"
TIMEOUT = (10, 40)


def get_json(session: requests.Session, url: str, token: str) -> tuple[int, dict | None]:
    response = session.get(
        url,
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
        timeout=TIMEOUT,
    )
    try:
        payload = response.json()
    except ValueError:
        payload = None
    return response.status_code, payload if isinstance(payload, dict) else None


def main() -> int:
    token = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "").strip()
    if not token:
        print(json.dumps({
            "status": "missing_secret",
            "secret_name": "UPSTOX_ANALYTICS_TOKEN",
            "token_value_exposed": False,
        }))
        return 2

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    to_date = today.isoformat()
    from_date = (today - timedelta(days=30)).isoformat()
    session = requests.Session()

    # Main-board equity probe: an index-only success is not sufficient for Athena.
    isin = "INE002A01018"
    instrument_key = quote(f"NSE_EQ|{isin}", safe="")
    candle_url = (
        f"{BASE}/v3/historical-candle/{instrument_key}/days/1/"
        f"{to_date}/{from_date}"
    )
    try:
        candle_status, candle_payload = get_json(session, candle_url, token)
        if candle_status in (401, 403):
            print(json.dumps({
                "status": "rejected",
                "http_status": candle_status,
                "message": "Upstox rejected the configured token or its API permissions.",
                "token_value_exposed": False,
            }))
            return 4
        if candle_status != 200 or not candle_payload:
            print(json.dumps({
                "status": "historical_api_error",
                "http_status": candle_status,
                "token_value_exposed": False,
            }))
            return 5
        candles = candle_payload.get("data", {}).get("candles")
        if candle_payload.get("status") != "success" or not isinstance(candles, list):
            print(json.dumps({
                "status": "unexpected_historical_schema",
                "http_status": candle_status,
                "token_value_exposed": False,
            }))
            return 6

        actions_url = f"{BASE}/v2/fundamentals/{isin}/corporate-actions"
        actions_status, actions_payload = get_json(session, actions_url, token)
        if actions_status in (401, 403):
            print(json.dumps({
                "status": "historical_access_ok_corporate_actions_rejected",
                "historical_http_status": candle_status,
                "corporate_actions_http_status": actions_status,
                "token_value_exposed": False,
            }))
            return 7
        if actions_status != 200 or not actions_payload:
            print(json.dumps({
                "status": "corporate_actions_api_error",
                "historical_http_status": candle_status,
                "corporate_actions_http_status": actions_status,
                "token_value_exposed": False,
            }))
            return 8
        action_rows = actions_payload.get("data")
        if actions_payload.get("status") != "success" or not isinstance(action_rows, list):
            print(json.dumps({
                "status": "unexpected_corporate_actions_schema",
                "historical_http_status": candle_status,
                "corporate_actions_http_status": actions_status,
                "token_value_exposed": False,
            }))
            return 9

        # Confirm Render has deployed the private ingestion bridge and that its
        # Neon schema is reachable. This call sends no market data.
        app_url = os.environ.get(
            "ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com"
        ).rstrip("/")
        private_response = session.get(
            app_url + "/api/internal/upstox/sync-state",
            headers={"Accept": "application/json", "Authorization": "Bearer " + token},
            timeout=TIMEOUT,
        )
        try:
            private_payload = private_response.json()
        except ValueError:
            private_payload = None
        if private_response.status_code != 200 or not isinstance(private_payload, dict):
            print(json.dumps({
                "status": "private_ingestion_bridge_unavailable",
                "private_http_status": private_response.status_code,
                "token_value_exposed": False,
            }))
            return 10
        if private_payload.get("status") != "connected" or not isinstance(private_payload.get("syncState"), dict):
            print(json.dumps({
                "status": "private_ingestion_store_not_ready",
                "private_http_status": private_response.status_code,
                "token_value_exposed": False,
            }))
            return 11
    except requests.RequestException as exc:
        print(json.dumps({
            "status": "network_error",
            "error_type": type(exc).__name__,
            "token_value_exposed": False,
        }))
        return 3

    print(json.dumps({
        "status": "authenticated",
        "provider": "Upstox",
        "historical_api": {
            "status": "available",
            "api": "Historical Candle V3",
            "http_status": candle_status,
            "instrument": f"NSE_EQ|{isin}",
            "window": {"from": from_date, "to": to_date},
            "candles_returned": len(candles),
        },
        "corporate_actions_api": {
            "status": "available",
            "api": "Corporate Actions",
            "http_status": actions_status,
            "events_returned": len(action_rows),
        },
        "private_athena_store": {
            "status": "connected",
            "http_status": private_response.status_code,
            "database_status": private_payload.get("corpus", {}).get("status", "not_started"),
        },
        "token_value_exposed": False,
        "raw_market_data_exposed": False,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
