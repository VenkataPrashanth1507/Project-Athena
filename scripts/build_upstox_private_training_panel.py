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
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "athena-audit"
START = os.getenv("ATHENA_FROM_DATE", "2024-11-12")
END = os.getenv("ATHENA_TO_DATE", "")
BASE = os.getenv("ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com").rstrip("/")
TOKEN = os.getenv("UPSTOX_ANALYTICS_TOKEN", "").strip()
PAGE_SIZE = 10000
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
    latest = corpus.get("toDate")
    if not latest:
        raise RuntimeError("Private Upstox corpus has no verified latest session date.")
    latest = str(latest)[:10]
    date.fromisoformat(latest)
    corpus["toDate"] = latest
    return corpus

def api_get(kind: str, offset: int, **params):
    query = {"kind": kind, "offset": offset, "limit": PAGE_SIZE, **params}
    response = requests.get(
        BASE + "/api/internal/upstox/export?" + urlencode(query),
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
        timeout=(20, 180),
    )
    if response.status_code != 200:
        raise RuntimeError(f"Private Upstox export failed: kind={kind}, HTTP {response.status_code}")
    payload = response.json()
    if payload.get("status") != "exported" or not isinstance(payload.get("rows"), list):
        raise RuntimeError(f"Private Upstox export returned invalid {kind} page.")
    return payload

def fetch_all(kind: str, **params):
    offset, rows, expected = 0, [], None
    while True:
        page = api_get(kind, offset, **params)
        if expected is None:
            expected = int(page["total"])
        elif int(page["total"]) != expected:
            raise RuntimeError(f"{kind} corpus changed while paging; restart export.")
        batch = page["rows"]
        rows.extend(batch)
        offset += len(batch)
        print(json.dumps({"export":kind,"received":len(rows),"total":expected}))
        if not batch or offset >= expected:
            break
    if len(rows) != expected:
        raise RuntimeError(f"Incomplete {kind} export: {len(rows)} of {expected}.")
    return rows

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
        dt = pd.to_datetime(value, errors="coerce", dayfirst=True)
        if not pd.isna(dt):
            return dt.normalize()
    return pd.NaT

def parse_ratio(value):
    match = re.search(r"(\d+)\s*:\s*(\d+)", str(value or ""))
    if not match:
        return None
    a, b = float(match.group(1)), float(match.group(2))
    return (a, b) if a > 0 and b > 0 else None

def adjust_actions(frame, actions):
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"]).dt.normalize()
    grouped = {}
    unsupported = set()
    audit = {"split_bonus_adjustments":0,"dividend_adjustments":0,"unsupported_rights_or_actions":0}
    available_isins = set(out["ISIN"].astype(str))
    for action in actions:
        isin = str(action.get("isin") or "")
        if isin not in available_isins:
            continue
        name = str(action.get("event_name") or "").lower()
        ex_date = event_date(action)
        if pd.isna(ex_date):
            unsupported.add(isin); audit["unsupported_rights_or_actions"] += 1; continue
        if ex_date < out["DATE"].min() or ex_date > out["DATE"].max():
            continue
        if "right" in name:
            unsupported.add(isin); audit["unsupported_rights_or_actions"] += 1; continue
        if "bonus" in name or "split" in name:
            ratio = parse_ratio(action.get("ratio"))
            if not ratio:
                unsupported.add(isin); audit["unsupported_rights_or_actions"] += 1; continue
            new, old = ratio
            # Upstox event ratios are new shares : existing shares.
            # Ratio is new shares : existing shares. A split adjusts
            # historical price by existing/new; bonus adjusts by existing/
            # (existing + bonus shares).
            factor = old / (old + new) if "bonus" in name else old / new
            if not 0 < factor < 100:
                unsupported.add(isin); audit["unsupported_rights_or_actions"] += 1; continue
            grouped.setdefault(isin, []).append((ex_date, "stock", factor))
        elif "dividend" in name:
            amount = pd.to_numeric(action.get("amount"), errors="coerce")
            if pd.isna(amount) or amount < 0:
                unsupported.add(isin); audit["unsupported_rights_or_actions"] += 1; continue
            grouped.setdefault(isin, []).append((ex_date, "dividend", float(amount)))
        else:
            unsupported.add(isin); audit["unsupported_rights_or_actions"] += 1
    for isin, events in grouped.items():
        mask = out["ISIN"].astype(str).eq(isin)
        # Apply actions chronologically so dividend reference prices include
        # only already-applied earlier adjustments.
        for ex_date, kind, value in sorted(events, key=lambda item: item[0]):
            pre = mask & out["DATE"].lt(ex_date)
            if kind == "stock":
                for col in ("OPEN","HIGH","LOW","CLOSE","PREV_CLOSE"):
                    if col in out: out.loc[pre,col] = pd.to_numeric(out.loc[pre,col],errors="coerce") * value
                out.loc[pre,"VOLUME"] = pd.to_numeric(out.loc[pre,"VOLUME"],errors="coerce") / value
                audit["split_bonus_adjustments"] += 1
            else:
                # Dividend adjustment: backward-adjust prior OHLC by the cash
                # distribution relative to the last pre-ex close.
                prior = out.loc[pre].sort_values("DATE")
                if len(prior):
                    ref = pd.to_numeric(prior.iloc[-1]["CLOSE"],errors="coerce")
                    factor = (ref - value) / ref if ref and ref > value else None
                    if factor and 0 < factor < 1:
                        for col in ("OPEN","HIGH","LOW","CLOSE","PREV_CLOSE"):
                            if col in out: out.loc[pre,col] = pd.to_numeric(out.loc[pre,col],errors="coerce") * factor
                        audit["dividend_adjustments"] += 1
                    else:
                        unsupported.add(isin); audit["unsupported_rights_or_actions"] += 1
    return out, unsupported, audit

def add_forward_target(frame):
    """Label the immediately following exchange session before PIT row filtering."""
    out=frame.copy()
    next_open=out.groupby("ISIN",sort=False)["OPEN"].shift(-1)
    next_close=out.groupby("ISIN",sort=False)["CLOSE"].shift(-1)
    out["FWD1_OPEN_TO_CLOSE"]=next_close/next_open-1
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
    verified_end = END or str(corpus["toDate"])
    universe_coverage_verified = (
        corpus.get("status") == "complete"
        and int(corpus.get("missingInstruments") or 0) == 0
        and int(corpus.get("processedInstruments") or 0) == int(corpus.get("matchedInstruments") or -1)
    )
    if verified_end < START:
        raise RuntimeError("Private Upstox corpus ends before the requested panel start.")
    candle_params={"fromDate":START,"toDate":verified_end}
    candles=fetch_all("candles",**candle_params)
    if not candles: raise RuntimeError("Private Upstox candle corpus is empty.")
    inst={str(x["isin"]):x for x in instruments}
    df=pd.DataFrame(candles)
    df["DATE"]=pd.to_datetime(df["session_date"],errors="coerce").dt.normalize()
    for c in ("open","high","low","close","volume"):
        df[c]=pd.to_numeric(df[c],errors="coerce")
    df=df.rename(columns={"open":"OPEN","high":"HIGH","low":"LOW","close":"CLOSE","volume":"VOLUME"})
    df["PREV_CLOSE"]=df.groupby("ISIN")["CLOSE"].shift(1)
    df["SYMBOL"]=df["trading_symbol"].astype(str).str.upper()
    df["SERIES"]="EQ"
    df["DATA_PROVIDER"]="UPSTOX_HISTORICAL_CANDLE_V3"
    df["DATA_RIGHTS_VERIFIED"]=True
    df["DATA_RIGHTS_EVIDENCE"]=RIGHTS_EVIDENCE
    df["DATA_RIGHTS_SCOPE"]=RIGHTS_SCOPE
    df["UNIVERSE_COVERAGE_VERIFIED"]=universe_coverage_verified
    df["PIT_ELIGIBLE"]=False
    df["PIT_MAPPING_STATUS"]="no_valid_snapshot"
    df["MARKET_CAP_CLASS"]="Unverified"
    for isin, indices in df.groupby("ISIN").groups.items():
        records=inst.get(str(isin),{}).get("pit_membership") or []
        for idx in indices:
            item=membership_for_day(records,df.at[idx,"DATE"].date())
            if item:
                # Upstox instrument keys are ISIN-stable; the symbol must be
                # the AMFI snapshot's historical NSE symbol for this session,
                # not today's symbol (which may have changed after a rename).
                df.at[idx,"SYMBOL"]=str(item["nse_symbol"]).strip().upper()
                df.at[idx,"PIT_ELIGIBLE"]=True
                df.at[idx,"PIT_MAPPING_STATUS"]="verified_small_mid_eq"
                df.at[idx,"MARKET_CAP_CLASS"]=item["category"]
    # Keep every exchange session through feature and target construction.
    # Filtering to PIT-eligible rows first would silently turn FWD1 into a
    # multi-session label whenever an instrument temporarily left the AMFI
    # Small/Mid universe or its PIT mapping was unavailable.
    df, unsupported, action_audit=adjust_actions(df,actions)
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
    keep=["DATE","SYMBOL","SERIES","ISIN","PIT_ELIGIBLE","PIT_MAPPING_STATUS","MARKET_CAP_CLASS","ASSET_CLASS","CORPORATE_ACTION_ADJUSTED","CORPORATE_ACTION_COVERAGE_VERIFIED","FWD1_OPEN_TO_CLOSE","DATA_PROVIDER","DATA_RIGHTS_VERIFIED","DATA_RIGHTS_EVIDENCE","DATA_RIGHTS_SCOPE","UNIVERSE_COVERAGE_VERIFIED"]+feature_cols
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
      "corporate_action_coverage_verified":False,
      "corporate_action_coverage_blocker":"Upstox corporate-actions documentation does not declare a complete historical coverage window; event absence cannot be treated as proof of no action.",
      "training_use_verified":True,
      "model_training_allowed":False,
      "public_display_or_redistribution_allowed":False,"raw_data_written_to_repo":False,
      "panel_path":str(target.relative_to(ROOT))
    }
    (OUT/"upstox_panel_manifest.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
