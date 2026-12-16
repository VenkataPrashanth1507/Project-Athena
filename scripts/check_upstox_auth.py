#!/usr/bin/env python3
"""Validate the Upstox Analytics token without disclosing it or account details."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests


def main() -> int:
    token = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "").strip()
    if not token:
        print(json.dumps({"status": "missing_secret", "secret_name": "UPSTOX_ANALYTICS_TOKEN"}))
        return 2

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    to_date = today.isoformat()
    from_date = (today - timedelta(days=7)).isoformat()
    instrument_key = quote("NSE_INDEX|Nifty 50", safe="")
    url = (
        "https://api.upstox.com/v3/historical-candle/"
        f"{instrument_key}/days/1/{to_date}/{from_date}"
    )
    try:
        response = requests.get(
            url,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
            },
            timeout=(10, 30),
        )
    except requests.RequestException as exc:
        print(json.dumps({
            "status": "network_error",
            "error_type": type(exc).__name__,
        }))
        return 3

    if response.status_code in (401, 403):
        print(json.dumps({
            "status": "rejected",
            "http_status": response.status_code,
            "message": "Upstox rejected the configured token or its API permissions.",
        }))
        return 4
    if response.status_code != 200:
        # Deliberately omit response body and headers; they can contain sensitive data.
        print(json.dumps({
            "status": "api_error",
            "http_status": response.status_code,
        }))
        return 5

    try:
        payload = response.json()
    except ValueError:
        print(json.dumps({"status": "invalid_api_response", "http_status": 200}))
        return 6

    if payload.get("status") != "success" or not isinstance(payload.get("data"), dict):
        print(json.dumps({"status": "unexpected_api_response", "http_status": 200}))
        return 7

    candles = payload["data"].get("candles")
    if not isinstance(candles, list):
        print(json.dumps({"status": "unexpected_candle_schema", "http_status": 200}))
        return 8

    print(json.dumps({
        "status": "authenticated",
        "api": "Upstox Historical Candle V3",
        "http_status": 200,
        "probe_instrument": "NSE_INDEX|Nifty 50",
        "probe_window": {"from": from_date, "to": to_date},
        "candles_returned": len(candles),
        "token_value_exposed": False,
        "account_details_exposed": False,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
