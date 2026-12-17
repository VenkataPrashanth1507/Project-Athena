#!/usr/bin/env python3
"""Build an audited, private Upstox panel from the private Neon export bridge.

No raw market data is committed to Git. Output is written under build/ (gitignored).
Only private personal research / ML use is allowed by the source-policy gate.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "athena-audit"
NSE_MOCK_SESSIONS = {date(2025, 4, 26)}
START = os.getenv("ATHENA_FROM_DATE", "2024-11-12")
END = os.getenv("ATHENA_TO_DATE", "")
BASE = os.getenv("ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com").rstrip("/")
TOKEN = os.getenv("UPSTOX_ANALYTICS_TOKEN", "").strip()
PAGE_SIZE = 3000
EXPORT_RETRIES = 6
RIGHTS_EVIDENCE = "https://upstox.com/developer/api-documentation/api-usage-policy/"
RIGHTS_SCOPE = "Private individual research only; includes analysis, backtesting and ML research; no public display, redistribution, or serving data to third parties."

def private_corpus_status():
    response = requests.get(
        BASE + "/api/internal/upstox/sync-state",
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
        timeout=(20, 60),
    )
    if response.status_code != 200:
        raise RuntimeError(f"Private Upstox corpus status failed: HTTP {response.status_code}")
    payload = response.json()
    corpus = payload.get("corpus") or {}
    corpus["dataRightsConfirmed"] = payload.get("dataRightsConfirmed") is True
    latest = corpus.get("toDate")
    if not latest:
        raise RuntimeError("Private Upstox corpus has no verified latest session date.")
    latest = str(latest)[:10]
    date.fromisoformat(latest)
    corpus["toDate"] = latest
    return corpus

EXPORT_HTTP = requests.Session()

def wait_for_keyset_export(to_date: str):
    """Wait until the deployed authenticated export route supports stable keyset paging."""
    headers = {"Authorization": "Bearer " + TOKEN, "Accept": "application/json"}
    base_query = {
        "kind": "candles", "offset": 0, "limit": 1,
        "fromDate": START, "toDate": to_date, "includeTotal": "false",
    }
    for attempt in range(16):
        try:
            first_response = EXPORT_HTTP.get(
                BASE + "/api/internal/upstox/export?" + urlencode(base_query),
                headers=headers, timeout=(20, 60),
            )
            if first_response.status_code == 200:
                first = first_response.json()
                cursor = first.get("nextCursor")
                rows = first.get("rows") or []
                if first.get("status") == "exported" and cursor and rows:
                    second_query = {
                        **base_query,
                        "cursorDate": cursor.get("sessionDate"),
                        "cursorIsin": cursor.get("isin"),
                    }
                    second_response = EXPORT_HTTP.get(
                        BASE + "/api/internal/upstox/export?" + urlencode(second_query),
                        headers=headers, timeout=(20, 60),
                    )
                    if second_response.status_code == 200:
                        second = second_response.json()
                        second_rows = second.get("rows") or []
                        if second.get("status") == "exported" and second_rows:
                            first_key = (str(rows[0]["session_date"]), str(rows[0]["isin"]))
                            second_key = (
                                str(second_rows[0]["session_date"]),
                                str(second_rows[0]["isin"]),
                            )
                            if second_key > first_key:
                                return
        except (requests.RequestException, ValueError, KeyError, TypeError):
            pass
        time.sleep(15 if attempt < 8 else 30)
    raise RuntimeError(
        "The private Upstox export service did not become keyset-pagination ready; "
        "the full historical panel was not built."
    )

def api_get(kind: str, offset: int, *, cursor=None, include_total=True, **params):
    query = {
        "kind": kind,
        "offset": offset,
        "limit": PAGE_SIZE,
        "includeTotal": "true" if include_total else "false",
        **params,
    }
    if cursor:
        query["cursorDate"] = cursor["sessionDate"]
        query["cursorIsin"] = cursor["isin"]
    url = BASE + "/api/internal/upstox/export?" + urlencode(query)
    headers = {"Authorization": "Bearer " + TOKEN, "Accept": "application/json"}
    last_error = "no response"
    for attempt in range(EXPORT_RETRIES):
        try:
            response = EXPORT_HTTP.get(url, headers=headers, timeout=(20, 180))
            if response.status_code in {408, 425, 429, 500, 502, 503, 504}:
                last_error = f"HTTP {response.status_code}"
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = min(float(retry_after), 30) if retry_after else min(2 ** attempt, 20)
                except ValueError:
                    delay = min(2 ** attempt, 20)
                time.sleep(delay)
                continue
            if response.status_code != 200:
                try:
                    error_payload = response.json()
                except ValueError:
                    error_payload = {}
                safe_error = str(error_payload.get("error") or error_payload.get("status") or "no diagnostic returned")[:240]
                date_window = (
                    f", from={params.get('fromDate')}, to={params.get('toDate')}"
                    if kind == "candles" else ""
                )
                raise RuntimeError(
                    f"Private Upstox export failed: kind={kind}, HTTP {response.status_code}"
                    f"{date_window}, reason={safe_error}"
                )
            payload = response.json()
            if payload.get("status") != "exported" or not isinstance(payload.get("rows"), list):
                raise RuntimeError(f"Private Upstox export returned invalid {kind} page.")
            return payload
        except requests.RequestException as exc:
            last_error = type(exc).__name__
            time.sleep(min(2 ** attempt, 20))
    cursor_note = f", cursor={cursor}" if cursor else f", offset={offset}"
    raise RuntimeError(
        f"Private Upstox export exhausted {EXPORT_RETRIES} retries: kind={kind}{cursor_note}, last={last_error}"
    )

def fetch_all(kind: str, **params):
    offset, rows, expected = 0, [], None
    cursor = None
    while True:
        page = api_get(
            kind,
            offset,
            cursor=cursor if kind == "candles" else None,
            include_total=(expected is None),
            **params,
        )
        if expected is None:
            if page.get("total") is None:
                raise RuntimeError(f"{kind} first export page omitted the corpus total.")
            expected = int(page["total"])
        elif page.get("total") is not None and int(page["total"]) != expected:
            raise RuntimeError(f"{kind} corpus changed while paging; restart export.")
        batch = page["rows"]
        rows.extend(batch)
        print(json.dumps({"export":kind,"received":len(rows),"total":expected}))
        if not batch:
            break
        if kind == "candles":
            next_cursor = page.get("nextCursor")
            if not next_cursor or next_cursor == cursor:
                if len(rows) < expected:
                    raise RuntimeError(f"Incomplete candles export: {len(rows)} of {expected}; cursor missing.")
                break
            cursor = next_cursor
        else:
            offset += len(batch)
            if offset >= expected:
                break
    if len(rows) != expected:
        raise RuntimeError(f"Incomplete {kind} export: {len(rows)} of {expected}.")
    return rows

def exclude_nse_mock_sessions(frame):
    """Drop exchange mock-session candles before sequential features and labels."""
    out = frame.copy()
    if "DATE" not in out.columns:
        raise ValueError("Session exclusion requires a DATE column.")
    dates = pd.to_datetime(out["DATE"], errors="coerce").dt.date
    return out.loc[~dates.isin(NSE_MOCK_SESSIONS)].copy()


def membership_for_day(records, session):
    matches = []
    for item in records or []:
        try:
            lo = date.fromisoformat(str(item.get("valid_from", "")))
            hi = date.fromisoformat(str(item.get("valid_to", "")))
        except ValueError:
            continue
        if lo <= session <= hi:
            matches.append(item)
    if len(matches) != 1:
        return None
    item = matches[0]
    if item.get("category") not in ("Small Cap", "Mid Cap"):
        return None
    if not item.get("nse_symbol"):
        return None
    return item

def apply_point_in_time_membership(frame, instruments):
    """Apply AMFI membership by ISIN and effective date, Small/Mid only."""
    out = frame.copy()
    out["PIT_ELIGIBLE"] = False
    out["PIT_MAPPING_STATUS"] = "no_valid_snapshot"
    out["MARKET_CAP_CLASS"] = "Unverified"
    for isin, indices in out.groupby("ISIN", sort=False).groups.items():
        records = instruments.get(str(isin), {}).get("pit_membership") or []
        idx = pd.Index(indices)
        day_dates = out.loc[idx, "DATE"].dt.date
        assigned = pd.Series(False, index=idx)
        for item in records:
            try:
                start = date.fromisoformat(str(item["valid_from"]))
                end = date.fromisoformat(str(item["valid_to"]))
            except (KeyError, TypeError, ValueError):
                continue
            if end < start:
                raise RuntimeError(f"Invalid AMFI validity interval for {isin}.")
            mask = day_dates.ge(start) & day_dates.le(end)
            if (assigned & mask).any():
                raise RuntimeError(f"Overlapping AMFI validity intervals for {isin}.")
            matched = day_dates.index[mask]
            category = str(item.get("category") or "")
            historical_symbol = str(item.get("nse_symbol") or "").strip().upper()
            if len(matched) and category in ("Small Cap", "Mid Cap") and historical_symbol:
                out.loc[matched, "SYMBOL"] = historical_symbol
                out.loc[matched, "PIT_ELIGIBLE"] = True
                out.loc[matched, "PIT_MAPPING_STATUS"] = "verified_small_mid_eq"
                out.loc[matched, "MARKET_CAP_CLASS"] = category
            assigned |= mask
    return out


def event_date(event):
    raw = event.get("raw_event") or {}
    # The private Neon export already normalizes Upstox expiry_date into
    # effective_date. Prefer that canonical date; retain raw-event fallbacks
    # for older stored rows and any event-detail-specific ex-date.
    candidates = [event.get("effective_date"), event.get("expiry_date"), raw.get("expiry_date")]
    details = event.get("event_details") or raw.get("event_details") or []
    for item in details:
        name = str(item.get("name", "")).lower()
        if "ex " in name and "date" in name:
            candidates.insert(0, item.get("value"))
    for value in candidates:
        # Neon exports canonical effective_date as ISO YYYY-MM-DD. Parse that
        # format explicitly before trying Upstox's human-readable DD Mon YYYY.
        dt = pd.to_datetime(value, format="%Y-%m-%d", errors="coerce")
        if pd.isna(dt):
            dt = pd.to_datetime(value, errors="coerce", dayfirst=True)
        if not pd.isna(dt):
            return dt.normalize()
    return pd.NaT

def probe_reference_action_history():
    """Check whether Upstox returns a known 2024 NSE corporate action.

    The NSE security page lists Reliance Industries' 1:1 bonus ex-date as
    2024-10-28. A matching event still would not prove complete coverage.
    """
    isin = "INE002A01018"
    url = f"https://api.upstox.com/v2/fundamentals/{isin}/corporate-actions"
    response = requests.get(
        url,
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
        timeout=(20, 60),
    )
    if response.status_code != 200:
        return {
            "status": "unavailable",
            "http_status": response.status_code,
            "known_2024_bonus_present": False,
            "full_historical_coverage_verified": False,
        }
    payload = response.json()
    events = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(events, list):
        return {
            "status": "invalid_response",
            "http_status": response.status_code,
            "known_2024_bonus_present": False,
            "full_historical_coverage_verified": False,
        }
    dates = []
    known_bonus = False
    for event in events:
        if not isinstance(event, dict):
            continue
        name = str(event.get("name") or event.get("event_name") or "").lower()
        ratio = str(event.get("ratio") or "").strip()
        ex_date = event_date(event)
        if not pd.isna(ex_date):
            dates.append(ex_date)
        if "bonus" in name and ratio == "1:1" and not pd.isna(ex_date) and ex_date.date().isoformat() == "2024-10-28":
            known_bonus = True
    return {
        "status": "available",
        "http_status": response.status_code,
        "reference_isin": isin,
        "events_returned": len(events),
        "earliest_event_date": min(dates).date().isoformat() if dates else None,
        "latest_event_date": max(dates).date().isoformat() if dates else None,
        "known_2024_bonus_present": known_bonus,
        "full_historical_coverage_verified": False,
        "raw_event_payload_exposed": False,
    }


def audit_actions(frame, actions):
    """Audit returned corporate actions without guessing adjustment semantics.

    Upstox documents the event ratio field but does not specify the ratio
    direction/normalization needed to transform historical OHLCV safely.
    Its API documentation also does not attest complete historical coverage.
    Therefore this builder preserves raw candles and blocks adjusted-price
    training until both questions are independently verified.
    """
    out = frame.copy()
    available_isins = set(out["ISIN"].astype(str))
    by_type = {}
    affected = set()
    undated = 0
    within_window = 0
    for action in actions:
        isin = str(action.get("isin") or "")
        if isin not in available_isins:
            continue
        name = str(action.get("event_name") or "unknown").strip().lower()
        kind = (
            "dividend" if "dividend" in name else
            "bonus" if "bonus" in name else
            "split" if "split" in name else
            "rights" if "right" in name else
            "other"
        )
        by_type[kind] = by_type.get(kind, 0) + 1
        ex_date = event_date(action)
        if pd.isna(ex_date):
            undated += 1
            continue
        if out["DATE"].min() <= ex_date <= out["DATE"].max():
            within_window += 1
            affected.add(isin)
    audit = {
        "events_returned_for_corpus_isins": int(sum(by_type.values())),
        "events_within_candle_window": int(within_window),
        "affected_isins_in_candle_window": int(len(affected)),
        "events_without_effective_date": int(undated),
        "event_counts_by_type": by_type,
        "ohlcv_adjustments_applied": 0,
        "ratio_semantics_verified": False,
        "historical_coverage_verified": False,
        "unsupported_rights_or_other_events": int(by_type.get("rights", 0) + by_type.get("other", 0)),
    }
    return out, set(), audit


def add_forward_target(frame):
    """Create distinct next-session discovery and executable-entry labels.

    FWD1_CLOSE_TO_CLOSE measures the official next-session gainer return from
    the prior close. FWD1_OPEN_TO_CLOSE measures the return available after a
    next-session open entry. FWD1_OPEN_GAP isolates the overnight gap.
    Construct all labels before PIT filtering so every label is exactly one
    exchange session ahead.
    """
    out=frame.copy()
    next_open=out.groupby("ISIN",sort=False)["OPEN"].shift(-1)
    next_close=out.groupby("ISIN",sort=False)["CLOSE"].shift(-1)
    current_close=pd.to_numeric(out["CLOSE"],errors="coerce")
    out["FWD1_CLOSE_TO_CLOSE"]=next_close/current_close-1
    out["FWD1_OPEN_TO_CLOSE"]=next_close/next_open-1
    out["FWD1_OPEN_GAP"]=next_open/current_close-1
    return out

def add_features(frame):
    pieces=[]
    for isin, g in frame.groupby("ISIN", sort=False):
        g=g.sort_values("DATE").copy()
        close=g["CLOSE"].astype(float)
        op=g["OPEN"].astype(float)
        high=g["HIGH"].astype(float)
        low=g["LOW"].astype(float)
        volume=g["VOLUME"].astype(float)
        prev=close.shift(1)
        ret=close.pct_change()
        for n in (1,3,5,10,20,60):
            g[f"RET{n}"]=close.pct_change(n)
        g["REL_VOL20"]=volume/(volume.rolling(20,min_periods=15).mean())
        turnover=close*volume
        g["REL_TURN20"]=turnover/(turnover.rolling(20,min_periods=15).mean())
        g["BREAK20"]=close/(high.shift(1).rolling(20,min_periods=15).max())-1
        g["CLOSE_LOCATION"]=((close-low)-(high-close))/(high-low).replace(0,np.nan)
        delta=close.diff()
        gain=delta.clip(lower=0).rolling(14,min_periods=10).mean()
        loss=(-delta.clip(upper=0)).rolling(14,min_periods=10).mean()
        rs=gain/loss.replace(0,np.nan)
        g["RSI14"]=100-(100/(1+rs))
        ema12=close.ewm(span=12,adjust=False,min_periods=12).mean()
        ema26=close.ewm(span=26,adjust=False,min_periods=26).mean()
        macd=ema12-ema26
        g["MACD_HIST"]=(macd-macd.ewm(span=9,adjust=False,min_periods=9).mean())/close
        tr=pd.concat([(high-low),(high-prev).abs(),(low-prev).abs()],axis=1).max(axis=1)
        g["ATR_PCT"]=tr.rolling(14,min_periods=10).mean()/close
        ma=close.rolling(20,min_periods=15).mean()
        sd=close.rolling(20,min_periods=15).std(ddof=0)
        g["BB_ZSCORE"]=(close-ma)/sd.replace(0,np.nan)
        lowest=low.rolling(14,min_periods=10).min()
        highest=high.rolling(14,min_periods=10).max()
        g["STOCH_K"]=100*(close-lowest)/(highest-lowest).replace(0,np.nan)
        direction=np.sign(close.diff()).fillna(0)
        obv=(direction*volume).cumsum()
        g["OBV_TREND20"]=obv.pct_change(20).replace([np.inf,-np.inf],np.nan)
        g["ASSET_CLASS"]="Equity"
        pieces.append(g)
    return pd.concat(pieces,ignore_index=True) if pieces else pd.DataFrame()

def main():
    if not TOKEN or not BASE.startswith("https://"):
        raise RuntimeError("Missing private Upstox credentials or HTTPS application endpoint.")
    date.fromisoformat(START)
    corpus=private_corpus_status()
    instruments=fetch_all("instruments")
    actions=fetch_all("actions")
    reference_action_probe=probe_reference_action_history()
    verified_end = END or str(corpus["toDate"])
    universe_coverage_verified = (
        corpus.get("status") == "complete"
        and int(corpus.get("missingInstruments") or 0) == 0
        and int(corpus.get("processedInstruments") or 0) == int(corpus.get("matchedInstruments") or -1)
    )
    if verified_end < START:
        raise RuntimeError("Private Upstox corpus ends before the requested panel start.")
    wait_for_keyset_export(verified_end)
    candle_params={"fromDate":START,"toDate":verified_end}
    candles=fetch_all("candles",**candle_params)
    if not candles: raise RuntimeError("Private Upstox candle corpus is empty.")
    inst={str(x["isin"]):x for x in instruments}
    df=pd.DataFrame(candles)
    df["ISIN"]=df["isin"].astype(str).str.strip().str.upper()
    df["DATE"]=pd.to_datetime(df["session_date"],errors="coerce").dt.normalize()
    for c in ("open","high","low","close","volume"):
        df[c]=pd.to_numeric(df[c],errors="coerce")
    df=df.rename(columns={"open":"OPEN","high":"HIGH","low":"LOW","close":"CLOSE","volume":"VOLUME"})
    # NSE's 2025-04-26 session was a mock session, not live cash-equity trading.
    # Remove it before any lagged features or forward targets are calculated.
    df=exclude_nse_mock_sessions(df)
    if df.empty: raise RuntimeError("No rows remain after NSE mock-session exclusions.")
    df["PREV_CLOSE"]=df.groupby("ISIN")["CLOSE"].shift(1)
    df["SYMBOL"]=df["ISIN"].astype(str).map(
        lambda isin: str(inst.get(str(isin), {}).get("trading_symbol") or "")
    ).str.upper()
    df["SERIES"]="EQ"
    df["DATA_PROVIDER"]="UPSTOX_HISTORICAL_CANDLE_V3"
    data_rights_confirmed = corpus.get("dataRightsConfirmed") is True
    df["DATA_RIGHTS_VERIFIED"]=data_rights_confirmed
    df["DATA_RIGHTS_EVIDENCE"]=RIGHTS_EVIDENCE
    df["DATA_RIGHTS_SCOPE"]=RIGHTS_SCOPE
    df["UNIVERSE_COVERAGE_VERIFIED"]=universe_coverage_verified
    # Vectorized per-ISIN AMFI interval join. The helper explicitly rejects
    # Large Cap rows and ambiguous/overlapping membership intervals.
    df=apply_point_in_time_membership(df,inst)
    # Keep every exchange session through feature and target construction.
    # Filtering to PIT-eligible rows first would silently turn FWD1 into a
    # multi-session label whenever an instrument temporarily left the AMFI
    # Small/Mid universe or its PIT mapping was unavailable.
    df, unsupported, action_audit=audit_actions(df,actions)
    if unsupported:
        df=df[~df["ISIN"].astype(str).isin(unsupported)].copy()
    if df.empty: raise RuntimeError("No rows remain after corporate-action exclusions.")
    df=add_features(df)
    df=df.sort_values(["DATE","ISIN"]).reset_index(drop=True)
    df=add_forward_target(df)
    # Only now admit rows with verified, session-specific Small/Mid identity.
    df=df[df["PIT_ELIGIBLE"]].copy()
    if df.empty: raise RuntimeError("No rows remain after point-in-time Small/Mid eligibility checks.")
    daily=df.groupby("DATE").agg(broad_ret5=("RET5","median"),broad_ret1=("RET1","median"))
    daily["market_vol20"]=daily["broad_ret1"].rolling(20,min_periods=15).std(ddof=0)
    df["BROAD_MARKET_RET5"]=df["DATE"].map(daily["broad_ret5"])
    df["MARKET_VOL20"]=df["DATE"].map(daily["market_vol20"])
    cap=df.groupby(["DATE","MARKET_CAP_CLASS"])["RET5"].median()
    df["CAP_BUCKET_RET5"]=[cap.get((d,c),np.nan) for d,c in zip(df["DATE"],df["MARKET_CAP_CLASS"])]
    # Upstox documents the event fields but does not declare the complete
    # historical coverage window of this endpoint. We must not certify a
    # price-adjusted training panel merely because the API returned events.
    # Keep the derived panel audit-only until coverage is independently attested.
    df["CORPORATE_ACTION_ADJUSTED"]=False
    df["CORPORATE_ACTION_COVERAGE_VERIFIED"]=False
    feature_cols=["RET1","RET3","RET5","RET10","RET20","RET60","REL_VOL20","REL_TURN20","BREAK20","CLOSE_LOCATION","RSI14","MACD_HIST","ATR_PCT","BB_ZSCORE","STOCH_K","OBV_TREND20","BROAD_MARKET_RET5","CAP_BUCKET_RET5","MARKET_VOL20"]
    keep=["DATE","SYMBOL","SERIES","ISIN","PIT_ELIGIBLE","PIT_MAPPING_STATUS","MARKET_CAP_CLASS","ASSET_CLASS","CORPORATE_ACTION_ADJUSTED","CORPORATE_ACTION_COVERAGE_VERIFIED","FWD1_CLOSE_TO_CLOSE","FWD1_OPEN_TO_CLOSE","FWD1_OPEN_GAP","DATA_PROVIDER","DATA_RIGHTS_VERIFIED","DATA_RIGHTS_EVIDENCE","DATA_RIGHTS_SCOPE","UNIVERSE_COVERAGE_VERIFIED"]+feature_cols
    panel=df[keep].replace([np.inf,-np.inf],np.nan)
    OUT.mkdir(parents=True,exist_ok=True)
    target=OUT/"price_panel_audit.parquet"
    panel.to_parquet(target,index=False)
    report={
      "status":"built_private_upstox_panel","provider":"Upstox Historical Candle V3",
      "source_rights_policy":RIGHTS_EVIDENCE,"use_scope":"private individual research only",
      "rows":len(panel),"unique_isins":int(panel["ISIN"].nunique()),
      "universe_coverage_verified":universe_coverage_verified,
      "corpus_status":corpus.get("status"),
      "corpus_matched_instruments":int(corpus.get("matchedInstruments") or 0),
      "corpus_processed_instruments":int(corpus.get("processedInstruments") or 0),
      "corpus_missing_instruments":int(corpus.get("missingInstruments") or 0),
      "sessions":int(panel["DATE"].nunique()),"first_session":str(panel["DATE"].min().date()),
      "last_session":str(panel["DATE"].max().date()),"unsupported_action_isins_excluded":len(unsupported),
      "corporate_action_audit":action_audit,
      "reference_action_history_probe":reference_action_probe,
      "corporate_action_coverage_verified":False,
      "corporate_action_coverage_blocker":(
          "Upstox corporate-actions documentation does not declare a complete historical coverage window or the ratio semantics required for split/bonus OHLCV transformations; "
          + ("the known NSE 2024-10-28 Reliance 1:1 bonus was absent from the Upstox response; " if not reference_action_probe.get("known_2024_bonus_present") else "a single known 2024 event was present but does not prove complete coverage; ")
          + "raw candles remain unadjusted."
      ),
      "training_use_verified":data_rights_confirmed,
      "user_private_use_confirmation_received":data_rights_confirmed,
      "model_training_allowed":False,
      "public_display_or_redistribution_allowed":False,"raw_data_written_to_repo":False,
      "panel_path":str(target.relative_to(ROOT))
    }
    (OUT/"upstox_panel_manifest.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
