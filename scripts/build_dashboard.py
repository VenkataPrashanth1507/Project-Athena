#!/usr/bin/env python3
"""Build a standalone NSE research dashboard from Athena's verified Parquet history."""
from __future__ import annotations
import json, math, re
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import requests
import numpy as np
import pandas as pd
from dashboard_metrics import add_market_session_features
from discovery_ensemble import build_discovery_ensemble

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "dashboard"
OUT.mkdir(parents=True, exist_ok=True)
KEY = ["SYMBOL", "SERIES"]

# Latest AMFI classification currently published on the official AMFI page.
# As of 25 Nov 2026, the newest available file is based on 30-Jun-2026.
AMFI_MARKET_CAP_URL = "https://portal.amfiindia.com/spages/AverageMarketCapitalization30Jun2026.xlsx"
AMFI_MARKET_CAP_AS_OF = "2026-06-30"
NSE_SECURITY_MASTER_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"

def load_market_cap_map():
    """Load official AMFI NSE-symbol classifications; fail closed on errors."""
    metadata = {
        "status": "unavailable",
        "source": "AMFI Categorisation of Stocks",
        "url": AMFI_MARKET_CAP_URL,
        "asOf": AMFI_MARKET_CAP_AS_OF,
        "message": "AMFI market-cap list could not be loaded; suggestions are withheld rather than include unclassified or Large-cap securities.",
        "isinMappingStatus": "not_loaded",
        "securityMasterSource": NSE_SECURITY_MASTER_URL
    }
    try:
        response = requests.get(
            AMFI_MARKET_CAP_URL,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/octet-stream,*/*",
                "Referer": "https://www.amfiindia.com/otherdata/categorisation-of-stocks",
            },
            timeout=30,
        )
        response.raise_for_status()
        if len(response.content) < 10000:
            raise ValueError("AMFI workbook response was unexpectedly small")
        raw_workbook = pd.read_excel(BytesIO(response.content), engine="openpyxl", header=None)
        header_idx = next(
            (idx for idx, row in raw_workbook.iterrows()
             if any("NSE" in re.sub(r"[^A-Z0-9]+", "", str(value).upper())
                    and "SYMBOL" in re.sub(r"[^A-Z0-9]+", "", str(value).upper())
                    for value in row.values)),
            None,
        )
        if header_idx is None:
            raise ValueError("AMFI workbook header row containing NSE Symbol was not found")
        workbook = raw_workbook.iloc[header_idx + 1:].copy()
        workbook.columns = [str(value).strip() for value in raw_workbook.iloc[header_idx].values]
        normalized = {
            re.sub(r"[^A-Z0-9]+", "", str(column).upper()): column
            for column in workbook.columns
        }
        symbol_col = next(
            (column for key, column in normalized.items()
             if key in {"NSESYMBOL", "NSESTOCKSYMBOL"} or ("NSE" in key and "SYMBOL" in key)),
            None,
        )
        category_col = next(
            (column for key, column in normalized.items()
             if "CATEGOR" in key or "CLASSIFICATION" in key),
            None,
        )
        isin_col = next((column for key, column in normalized.items() if key in {"ISIN", "ISINNUMBER"}), None)
        rank_col = next(
            (column for key, column in normalized.items()
             if key in {"RANK", "AMFIRANK", "MARKETCAPRANK", "SRNO", "SERIALNO"}
             or ("RANK" in key and "AVERAGE" not in key)),
            None,
        )
        if symbol_col is None or isin_col is None or (category_col is None and rank_col is None):
            raise ValueError("Expected NSE Symbol, ISIN and AMFI category/rank columns were not found")
        mapping = {}
        isin_mapping = {}
        for _, row in workbook.iterrows():
            ticker = str(row.get(symbol_col, "")).strip().upper()
            isin = str(row.get(isin_col, "")).strip().upper()
            label = str(row.get(category_col, "")).strip().title() if category_col else ""
            if label not in {"Small Cap", "Mid Cap", "Large Cap"} and rank_col:
                try:
                    rank = int(float(row.get(rank_col)))
                except (TypeError, ValueError):
                    continue
                label = "Large Cap" if rank <= 100 else "Mid Cap" if rank <= 250 else "Small Cap"
            if label in {"Small Cap", "Mid Cap", "Large Cap"}:
                if ticker and ticker not in {"-", "NAN", "NONE"}:
                    mapping[ticker] = label
                if re.fullmatch(r"INE[A-Z0-9]{9}", isin):
                    isin_mapping[isin] = label
        if not mapping:
            raise ValueError("AMFI workbook contained no usable NSE-symbol classifications")
        if not isin_mapping:
            raise ValueError("AMFI workbook contained no usable ISIN classifications")
        metadata.update({
            "status": "available",
            "mappedSymbols": len(mapping),
            "mappedIsins": len(isin_mapping),
            "message": "Official AMFI categories are keyed by ISIN and cross-checked against NSE symbols. Large Cap and unclassified names are excluded."
        })
        return mapping, isin_mapping, metadata
    except Exception as exc:
        metadata["message"] += " Reason: " + type(exc).__name__
        return {}, {}, metadata


def load_nse_security_master():
    """Load the official NSE main-board symbol/series/ISIN crosswalk."""
    metadata = {"status": "unavailable", "source": NSE_SECURITY_MASTER_URL, "mappedSecurities": 0}
    try:
        response = requests.get(
            NSE_SECURITY_MASTER_URL,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
                "Accept": "text/csv,*/*",
            },
            timeout=30,
        )
        response.raise_for_status()
        if len(response.content) < 10000:
            raise ValueError("NSE security master response was unexpectedly small")
        master = pd.read_csv(BytesIO(response.content))
        normalized = {
            re.sub(r"[^A-Z0-9]+", "", str(column).upper()): column
            for column in master.columns
        }
        symbol_col = next((column for key, column in normalized.items() if key == "SYMBOL"), None)
        series_col = next((column for key, column in normalized.items() if key == "SERIES"), None)
        isin_col = next((column for key, column in normalized.items() if key in {"ISINNUMBER", "ISIN"}), None)
        if not all([symbol_col, series_col, isin_col]):
            raise ValueError("NSE security master is missing SYMBOL, SERIES or ISIN NUMBER")
        mapping = {}
        for _, row in master.iterrows():
            symbol = str(row.get(symbol_col, "")).strip().upper()
            series = str(row.get(series_col, "")).strip().upper()
            isin = str(row.get(isin_col, "")).strip().upper()
            if symbol and series and re.fullmatch(r"INE[A-Z0-9]{9}", isin):
                mapping[(symbol, series)] = isin
        if not mapping:
            raise ValueError("NSE security master contained no usable symbol/series/ISIN rows")
        metadata.update({"status": "available", "mappedSecurities": len(mapping)})
        return mapping, metadata
    except Exception as exc:
        metadata["message"] = "NSE security master unavailable: " + type(exc).__name__
        return {}, metadata


def load_assistant_suggestions(market_cap_map):
    """Load research discovery and paper-trade lists as independent outputs."""
    path = DATA / "suggestions" / "current.json"
    empty = {
        "status": "not_available",
        "source": "Daily Equity Setups assistant forecast",
        "forecastDate": None,
        "batchId": None,
        "publishedAt": None,
        "discoveryStatus": "unavailable",
        "noResearchDiscoveries": None,
        "noExecutableCandidates": None,
        "researchCandidates": [],
        "candidates": [],
        "message": "No assistant forecast has been published to the dashboard feed yet."
    }
    if not path.exists():
        return empty
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not isinstance(raw.get("candidates", []), list):
            raise ValueError("Invalid assistant forecast schema")
        split_lists = "researchCandidates" in raw
        if split_lists and not isinstance(raw.get("researchCandidates"), list):
            raise ValueError("researchCandidates must be an array")
        forecast_date = str(raw.get("forecastDate") or "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", forecast_date):
            raise ValueError("Missing or invalid forecastDate")

        # Schema-v2 forecasts must prove that their discovery session and
        # underlying Upstox corpus reach the latest required completed session.
        # Never let a non-empty but stale research list imply current discovery.
        data_freshness = raw.get("dataFreshness")
        freshness_reasons = []
        if raw.get("schemaVersion") == 2:
            # The legacy Upstox assistant feed is disabled. Only an explicitly
            # NSE-sourced forecast may be considered, and its date is checked
            # against the actual NSE session manifest, not self-reported metadata.
            provider = str(
                data_freshness.get("provider")
                or data_freshness.get("source")
                or raw.get("dataProvider")
                or ""
            ).strip().lower() if isinstance(data_freshness, dict) else ""
            if provider not in {"nse", "nse cash equity", "nse_cash_equity"}:
                freshness_reasons.append(
                    "legacy non-NSE assistant forecast is disabled; an NSE-only forecast is required"
                )
            else:
                required_session = str(data_freshness.get("requiredLatestCompletedSession") or "")
                latest_nse = str(data_freshness.get("latestNseSession") or "")
                discovery_as_of = str(raw.get("discoveryAsOf") or "")
                date_re = r"\d{4}-\d{2}-\d{2}"
                if not re.fullmatch(date_re, required_session):
                    freshness_reasons.append("requiredLatestCompletedSession is invalid")
                if not re.fullmatch(date_re, latest_nse):
                    freshness_reasons.append("latestNseSession is missing or invalid")
                else:
                    try:
                        nse_manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
                        actual_latest = max(str(value) for value in nse_manifest.get("sessions", {}))
                        if actual_latest < required_session:
                            freshness_reasons.append(
                                f"actual NSE archive through {actual_latest} is behind required session {required_session}"
                            )
                        if latest_nse != actual_latest:
                            freshness_reasons.append(
                                f"forecast NSE freshness date {latest_nse} does not match actual NSE archive date {actual_latest}"
                            )
                    except Exception as exc:
                        freshness_reasons.append(
                            "local NSE manifest could not be verified: " + type(exc).__name__
                        )
                if not re.fullmatch(date_re, discovery_as_of):
                    freshness_reasons.append("discoveryAsOf is missing or invalid")
                elif discovery_as_of < required_session:
                    freshness_reasons.append(
                        f"discovery snapshot {discovery_as_of} is behind required session {required_session}"
                    )

        if freshness_reasons:
            return {
                **empty,
                "status": "data_blocked",
                "forecastDate": forecast_date,
                "targetSession": raw.get("targetSession"),
                "discoveryAsOf": raw.get("discoveryAsOf"),
                "batchId": raw.get("batchId"),
                "publishedAt": raw.get("publishedAt"),
                "dataFreshness": data_freshness if isinstance(data_freshness, dict) else None,
                "discoveryStatus": "data_blocked",
                "noResearchDiscoveries": None,
                "noExecutableCandidates": True,
                "researchCandidates": [],
                "candidates": [],
                "message": "Saved forecast withheld by the freshness gate: " + "; ".join(freshness_reasons),
            }

        def normalise(items, fallback_status):
            valid, excluded = [], 0
            for item in items:
                if not isinstance(item, dict):
                    excluded += 1
                    continue
                symbol = str(item.get("symbol") or item.get("ticker") or "").strip().upper()
                series = str(item.get("series") or "EQ").strip().upper()
                category = market_cap_map.get(symbol)
                if not symbol or series != "EQ" or category not in {"Small Cap", "Mid Cap"}:
                    excluded += 1
                    continue
                supplied_category = str(item.get("marketCapClass") or category).strip().title()
                if supplied_category != category:
                    excluded += 1
                    continue
                row = dict(item)
                row["symbol"] = symbol
                row["series"] = series
                row["marketCapClass"] = category
                try:
                    row["rank"] = int(row.get("rank") or len(valid) + 1)
                except (TypeError, ValueError, OverflowError):
                    row["rank"] = len(valid) + 1
                row["rationale"] = row.get("rationale") or row.get("reason") or []
                if isinstance(row["rationale"], str):
                    row["rationale"] = [row["rationale"]]
                row["riskFlags"] = row.get("riskFlags") or row.get("risk_flags") or []
                if isinstance(row["riskFlags"], str):
                    row["riskFlags"] = [row["riskFlags"]]
                row.setdefault("tradeabilityStatus", fallback_status)
                valid.append(row)
            valid.sort(key=lambda row: row["rank"])
            return valid[:10], excluded

        # In the split schema, candidates means paper-trade admissions only.
        # Research discoveries are never removed because prediction or execution
        # gates fail. For legacy files, preserve the old candidate list as a
        # research list but do not infer that an empty list means no discoveries.
        research_items = raw.get("researchCandidates", []) if split_lists else raw.get("candidates", [])
        paper_items = raw.get("candidates", [])
        research, research_excluded = normalise(
            research_items, "Research only · prediction/execution checks pending"
        )
        paper, paper_excluded = normalise(
            paper_items, "Conditional paper-trade candidate · verify live gate"
        )

        explicit_no_research = raw.get("noResearchDiscoveries")
        if explicit_no_research is None and split_lists:
            no_research = not bool(research) and raw.get("discoveryStatus") == "no_discoveries"
        elif explicit_no_research is None:
            no_research = False if research else None
        else:
            no_research = bool(explicit_no_research)

        discovery_status = str(raw.get("discoveryStatus") or "")
        if research:
            discovery_status = "available"
        elif no_research is True:
            discovery_status = "no_discoveries"
        elif (research_excluded and not research) or (not split_lists and not research):
            discovery_status = "data_blocked"
        elif not discovery_status:
            discovery_status = "unavailable"

        classification_blocked = bool(research_items or paper_items) and not market_cap_map
        if classification_blocked:
            discovery_status = "classification_unverified"

        status = "available" if (research or paper) else (
            "empty" if no_research is True else "data_blocked"
        )
        return {
            "status": status,
            "source": str(raw.get("source") or "Daily Equity Setups assistant forecast"),
            "forecastDate": forecast_date,
            "targetSession": raw.get("targetSession"),
            "discoveryAsOf": raw.get("discoveryAsOf"),
            "batchId": raw.get("batchId"),
            "publishedAt": raw.get("publishedAt"),
            "dataCutoff": raw.get("dataCutoff"),
            "dataFreshness": data_freshness,
            "discoveryStatus": discovery_status,
            "noResearchDiscoveries": no_research,
            "noExecutableCandidates": bool(raw.get("noExecutableCandidates"))
                if raw.get("noExecutableCandidates") is not None else not bool(paper),
            "noQualifyingCandidates": no_research is True,  # Deprecated alias; discovery only.
            "excludedByAmfiGate": research_excluded + paper_excluded,
            "excludedResearchByAmfiGate": research_excluded,
            "excludedPaperByAmfiGate": paper_excluded,
            "separateLists": split_lists,
            "researchCandidates": research,
            "candidates": paper,
            "message": str(raw.get("message") or raw.get("summary") or "")
        }
    except Exception as exc:
        empty["status"] = "invalid"
        empty["discoveryStatus"] = "invalid"
        empty["message"] = "Assistant forecast file could not be validated: " + type(exc).__name__
        return empty

def nval(x, digits=2):
    return None if x is None or not np.isfinite(x) else round(float(x), digits)

def pval(x, digits=2):
    return None if x is None or not np.isfinite(x) else round(float(x) * 100, digits)

def liq_band(x):
    if pd.isna(x): return "Insufficient history"
    if x < .25: return "Very thin"
    if x < 1: return "Thin"
    if x < 5: return "Lower liquidity"
    if x < 20: return "Moderate"
    return "Higher liquidity"

def record(r):
    return {
        "symbol": str(r.SYMBOL), "series": str(r.SERIES), "isin": str(getattr(r, "ISIN", "")), "group": str(r.SERIES_GROUP),
        "assetClass": str(r.ASSET_CLASS),
        "marketCapClass": str(getattr(r, "MARKET_CAP_CLASS", "Unclassified")),
        "open": nval(getattr(r, "OPEN_PRICE", None)),
        "high": nval(getattr(r, "HIGH_PRICE", None)),
        "low": nval(getattr(r, "LOW_PRICE", None)),
        "close": nval(r.CLOSE_PRICE),
        "volatility20": nval(getattr(r, "VOLATILITY20", None), 6),
        "ret1": pval(r.RET1), "ret5": pval(r.RET5),
        "ret20": pval(r.RET20), "ret60": pval(r.RET60), "ret120": pval(r.RET120),
        "volume": nval(r.TTL_TRD_QNTY, 0),
        "turnover": nval(r.TURNOVER_CR), "relVol": nval(r.REL_VOL20),
        "relTurn": nval(r.REL_TURN20), "delivery": nval(r.DELIV_PER),
        "deliveryPremium": nval(r.DELIV_PREMIUM),
        "breakout": bool(r.BREAK20) if pd.notna(r.BREAK20) else None,
        "liquidity": str(r.LIQUIDITY_BAND), "medianTurnover": nval(r.LIQUIDITY_MED20_CR),
        "score": nval(r.RADAR_SCORE, 1), "evidence": str(r.EVIDENCE_LABEL),
        "evidenceComponents": int(getattr(r, "EVIDENCE_COMPONENTS", 0)),
        "discovery": str(r.DISCOVERY_CLASS),
        "fwd1": pval(r.FWD1), "fwd5": pval(r.FWD5), "fwd10": pval(r.FWD10)
    }

def load():
    paths = sorted((DATA / "normalized").glob("sec_bhavdata_full_*.parquet"))
    if not paths: raise RuntimeError("No normalized Parquet files found")
    df = pd.concat([pd.read_parquet(p) for p in paths], ignore_index=True, sort=False)
    manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    cov = json.loads((DATA / "reports" / "coverage_summary.json").read_text(encoding="utf-8"))
    return df, manifest, cov, paths

def main():
    raise SystemExit(
        "The legacy NSE dashboard builder is retired. "
        "Project Athena now serves private Upstox research through the authenticated dashboard."
    )
    df, manifest, cov, parquet_paths = load()
    df.columns = [str(c).strip().upper() for c in df.columns]
    required = {"SYMBOL","SERIES","EXCHANGE_DATE","PREV_CLOSE","HIGH_PRICE","CLOSE_PRICE","TTL_TRD_QNTY","TURNOVER_LACS"}
    missing = required - set(df.columns)
    if missing: raise RuntimeError("Missing required fields: " + ",".join(sorted(missing)))
    numeric = ["PREV_CLOSE","OPEN_PRICE","HIGH_PRICE","LOW_PRICE","CLOSE_PRICE","AVG_PRICE","TTL_TRD_QNTY","TURNOVER_LACS","NO_OF_TRADES","DELIV_QTY","DELIV_PER"]
    for c in numeric:
        if c in df: df[c] = pd.to_numeric(df[c], errors="coerce")
    df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip().str.upper()
    df["SERIES"] = df["SERIES"].astype(str).str.strip().str.upper()
    df["DATE"] = pd.to_datetime(df["EXCHANGE_DATE"], errors="coerce").dt.normalize()
    df = df.dropna(subset=["DATE","SYMBOL","SERIES"]).sort_values(KEY+["DATE"]).reset_index(drop=True)
    df["TURNOVER_CR"] = df["TURNOVER_LACS"] / 100
    df = add_market_session_features(df)
    equity_mask = df["ASSET_CLASS"].astype(str).str.startswith("Equity")
    df["RANK_RET1"] = np.nan
    df["RANK_RET5"] = np.nan
    equity_daily = df.loc[equity_mask].groupby("DATE", sort=False, observed=True)
    df.loc[equity_mask, "RANK_RET1"] = equity_daily["RET1"].rank(pct=True).to_numpy()
    df.loc[equity_mask, "RANK_RET5"] = equity_daily["RET5"].rank(pct=True).to_numpy()
    df["VOL_SCORE"] = (np.log(df["REL_VOL20"].clip(lower=.01))/math.log(5)).clip(0,1)
    df["TURN_SCORE"] = (np.log(df["REL_TURN20"].clip(lower=.01))/math.log(5)).clip(0,1)
    df["DELIV_SCORE"] = ((df["DELIV_PREMIUM"]-.8)/1.0).clip(0,1)
    weights = [("RANK_RET1",25),("RANK_RET5",20),("VOL_SCORE",20),("BREAK20",15),("DELIV_SCORE",10),("TURN_SCORE",10)]
    score = pd.Series(0.0,index=df.index); evidence = pd.Series(0,index=df.index,dtype="int8")
    for col,w in weights:
        v=pd.to_numeric(df[col],errors="coerce"); valid=v.notna()
        score.loc[valid] += v.loc[valid].clip(0,1)*w; evidence.loc[valid]+=1
    df["RADAR_SCORE"]=score; df["EVIDENCE_COMPONENTS"]=evidence
    df["EVIDENCE_LABEL"]=np.select([evidence>=6,evidence>=4,evidence>=2],["Broad evidence","Moderate evidence","Limited evidence"],default="Insufficient evidence")
    df["DISCOVERY_CLASS"]=np.select(
        [df["SERIES"].isin(["SM","ST","SZ"]),df["LIQUIDITY_MED20_CR"]<.25,
         df["LIQUIDITY_MED20_CR"]<1,df["LIQUIDITY_MED20_CR"]<5],
        ["SME focus","Very thin liquidity","Thin liquidity","Lower-liquidity focus"],
        default="Broader equity universe")
    latest_date = df["DATE"].max()
    latest = df[df["DATE"].eq(latest_date)].copy()
    # Candidate universe: NSE main-board common-equity EQ/BZ series only.
    # SME, partly-paid, BE rights-entitlement ambiguity, non-equity and other
    # unclassified series remain in source history but never enter the Radar.
    mainboard = latest[
        latest["SERIES"].astype(str).str.upper().isin(["EQ", "BZ"])
        & latest["ASSET_CLASS"].eq("Equity")
        & (latest["CLOSE_PRICE"] > 0)
        & (latest["TTL_TRD_QNTY"] > 0)
    ].copy()
    market_cap_map, market_cap_isin_map, market_cap_meta = load_market_cap_map()
    nse_security_map, nse_security_meta = load_nse_security_master()
    mainboard["ISIN"] = [
        nse_security_map.get((str(symbol).upper(), str(series).upper()), "")
        for symbol, series in zip(mainboard["SYMBOL"], mainboard["SERIES"])
    ]
    mainboard["AMFI_SYMBOL_CLASS"] = mainboard["SYMBOL"].map(market_cap_map).fillna("Unclassified")
    mainboard["MARKET_CAP_CLASS"] = mainboard["ISIN"].map(market_cap_isin_map).fillna("Unclassified")
    both_classified = (
        mainboard["AMFI_SYMBOL_CLASS"].isin(["Small Cap", "Mid Cap", "Large Cap"])
        & mainboard["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap", "Large Cap"])
    )
    mapping_conflict = both_classified & mainboard["AMFI_SYMBOL_CLASS"].ne(mainboard["MARKET_CAP_CLASS"])
    mapping_unverified = ~both_classified
    mainboard.loc[mapping_conflict | mapping_unverified, "MARKET_CAP_CLASS"] = "Unclassified"
    verified_market_cap_map = {}
    for (symbol, series), isin in nse_security_map.items():
        category = market_cap_isin_map.get(isin)
        if series in {"EQ", "BZ"} and category in {"Small Cap", "Mid Cap", "Large Cap"}:
            if market_cap_map.get(symbol) == category:
                verified_market_cap_map[symbol] = category
    market_cap_map = verified_market_cap_map
    if nse_security_meta["status"] != "available":
        market_cap_meta["status"] = "unavailable"
        market_cap_meta["message"] += " Official NSE ISIN security-master crosswalk is unavailable; candidate classification is withheld."
    market_cap_meta["isinMappingStatus"] = nse_security_meta["status"]
    market_cap_meta["nseSecurityMasterSecurities"] = nse_security_meta["mappedSecurities"]
    market_cap_meta["isinMatchedMainboardSymbols"] = int(mainboard["ISIN"].ne("").sum())
    market_cap_meta["amfiSymbolIsinConflicts"] = int(mapping_conflict.sum())
    market_cap_meta["unverifiedSymbolIsinPairs"] = int(mapping_unverified.sum())
    active = mainboard[mainboard["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap"])].copy()
    # Re-rank the current eligible cross-section only. Large caps and SME names
    # cannot influence today's small/mid-cap discovery score.
    active["RANK_RET1"] = pd.to_numeric(active["RET1"], errors="coerce").rank(pct=True)
    active["RANK_RET5"] = pd.to_numeric(active["RET5"], errors="coerce").rank(pct=True)
    active["VOL_SCORE"] = (np.log(pd.to_numeric(active["REL_VOL20"], errors="coerce").clip(lower=.01)) / math.log(5)).clip(0, 1)
    active["TURN_SCORE"] = (np.log(pd.to_numeric(active["REL_TURN20"], errors="coerce").clip(lower=.01)) / math.log(5)).clip(0, 1)
    active["DELIV_SCORE"] = ((pd.to_numeric(active["DELIV_PREMIUM"], errors="coerce") - .8) / 1.0).clip(0, 1)
    active_score = pd.Series(0.0, index=active.index)
    active_evidence = pd.Series(0, index=active.index, dtype="int8")
    for column, weight in [("RANK_RET1", 25), ("RANK_RET5", 20), ("VOL_SCORE", 20),
                           ("BREAK20", 15), ("DELIV_SCORE", 10), ("TURN_SCORE", 10)]:
        values = pd.to_numeric(active[column], errors="coerce")
        valid = values.notna()
        active_score.loc[valid] += values.loc[valid].clip(0, 1) * weight
        active_evidence.loc[valid] += 1
    active["RADAR_SCORE"] = active_score
    active["EVIDENCE_COMPONENTS"] = active_evidence
    active["EVIDENCE_LABEL"] = np.select(
        [active_evidence >= 5, active_evidence >= 3, active_evidence >= 2],
        ["Broad evidence", "Moderate evidence", "Limited evidence"],
        default="Insufficient evidence",
    )
    active["DISCOVERY_CLASS"] = np.select(
        [active["LIQUIDITY_MED20_CR"] < .25, active["LIQUIDITY_MED20_CR"] < 1,
         active["LIQUIDITY_MED20_CR"] < 5],
        ["Very thin liquidity", "Thin liquidity", "Lower-liquidity focus"],
        default="Broader mainboard small/mid-cap universe",
    )
    market_cap_meta["matchedLatestSymbols"] = int(mainboard.loc[mainboard["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap", "Large Cap"]), "SYMBOL"].nunique())
    market_cap_meta["eligibleSmallMidMainboardSymbols"] = int(active["SYMBOL"].nunique())
    market_cap_meta["unclassifiedLatestSymbols"] = int(mainboard.loc[mainboard["MARKET_CAP_CLASS"].eq("Unclassified"), "SYMBOL"].nunique())
    assistant_suggestions = load_assistant_suggestions(market_cap_map)
    def latest_records(x,sortcol,ascending=False):
        z=x.sort_values(sortcol,ascending=ascending).head(100)
        return [record(r) for r in z.itertuples(index=False)]
    daily=[]
    for d,x in df.groupby("DATE",sort=True):
        equity_x = x[x["ASSET_CLASS"].eq("Equity")]
        r=equity_x["RET1"].dropna()
        daily.append({"date":d.strftime("%Y-%m-%d"),"adv":int((r>0).sum()),"dec":int((r<0).sum()),
          "unch":int((r==0).sum()),"median":None if r.empty else float(r.median()*100),
          "turnover":float(equity_x["TURNOVER_CR"].fillna(0).sum()),"securities":int(equity_x["SYMBOL"].nunique()),
          "g5":int((r>=.05).sum()),"l5":int((r<=-.05).sum())})

    latest_ret1 = pd.to_numeric(active["RET1"], errors="coerce").dropna()
    latest_ret5 = pd.to_numeric(active["RET5"], errors="coerce").dropna()
    latest_ret20 = pd.to_numeric(active["RET20"], errors="coerce").dropna()
    advancers = int((latest_ret1 > 0).sum())
    decliners = int((latest_ret1 < 0).sum())
    unchanged = int((latest_ret1 == 0).sum())
    breadth_total = advancers + decliners
    advancing_pct = nval(100 * advancers / breadth_total) if breadth_total else None
    positive5_pct = nval(100 * (latest_ret5 > 0).mean()) if not latest_ret5.empty else None
    positive20_pct = nval(100 * (latest_ret20 > 0).mean()) if not latest_ret20.empty else None
    volume_history = pd.to_numeric(active["REL_VOL20"], errors="coerce").dropna()
    volume_expanding = int((volume_history >= 1.5).sum())
    volume_expanding_pct = nval(100 * volume_expanding / len(volume_history)) if len(volume_history) else None
    breakout_mask = pd.to_numeric(active["BREAK20"], errors="coerce").eq(1)
    confirmed_breakout_mask = (
        breakout_mask
        & pd.to_numeric(active["REL_VOL20"], errors="coerce").ge(1.5)
        & pd.to_numeric(active["LIQUIDITY_MED20_CR"], errors="coerce").ge(0.25)
    )
    breakout_count = int(breakout_mask.sum())
    confirmed_breakout_count = int(confirmed_breakout_mask.sum())
    thin_mask = active["LIQUIDITY_BAND"].isin(["Very thin", "Thin"])
    thin_count = int(thin_mask.sum())
    thin_pct = nval(100 * thin_count / len(active)) if len(active) else None
    daily_iqr = pval(latest_ret1.quantile(0.75) - latest_ret1.quantile(0.25)) if not latest_ret1.empty else None

    if advancing_pct is None:
        regime = "Insufficient breadth history"
    elif advancing_pct >= 60 and (positive5_pct is None or positive5_pct >= 55):
        regime = "Broad positive participation"
    elif advancing_pct <= 40 and (positive5_pct is None or positive5_pct <= 45):
        regime = "Broad negative participation"
    elif advancing_pct >= 55:
        regime = "Positive but selective"
    elif advancing_pct <= 45:
        regime = "Weak participation"
    else:
        regime = "Mixed participation"

    rationale = (
        f"{advancing_pct:.1f}% of securities with a valid daily return advanced today; "
        f"{positive5_pct:.1f}% of securities with a valid five-session return are positive."
        if advancing_pct is not None and positive5_pct is not None
        else "The latest session does not contain enough valid return observations for a full breadth reading."
    )
    observations = []
    if advancing_pct is not None and advancing_pct >= 60:
        observations.append(f"Broad daily participation: {advancers:,} advancers versus {decliners:,} decliners.")
    elif advancing_pct is not None and advancing_pct <= 40:
        observations.append(f"Weak daily participation: {decliners:,} decliners versus {advancers:,} advancers.")
    if positive5_pct is not None and advancing_pct is not None:
        if positive5_pct >= 60 and advancing_pct < 50:
            observations.append("Five-session participation remains positive despite a weaker latest session.")
        elif positive5_pct <= 40 and advancing_pct > 50:
            observations.append("The latest session improved, but five-session participation remains weak.")
    if volume_expanding_pct is not None and volume_expanding_pct >= 20:
        observations.append(
            f"{volume_expanding:,} securities ({volume_expanding_pct:.1f}% of those with history) traded at least 1.5× their own 20-session median volume."
        )
    if confirmed_breakout_count:
        observations.append(
            f"{confirmed_breakout_count:,} securities closed above their prior 20-session high with volume expansion and at least ₹0.25 Cr median turnover."
        )
    if thin_pct is not None and thin_pct >= 25:
        observations.append(
            f"{thin_pct:.1f}% of the active equity universe is in the very-thin or thin liquidity bands; execution risk is elevated."
        )
    if not observations:
        observations.append("No dominant breadth or activity extreme stands out; use the watchlists as a research starting point.")

    momentum_mask = (
        pd.to_numeric(active["RET1"], errors="coerce").gt(0)
        & pd.to_numeric(active["RET5"], errors="coerce").gt(0)
        & pd.to_numeric(active["REL_VOL20"], errors="coerce").ge(1.5)
        & pd.to_numeric(active["RADAR_SCORE"], errors="coerce").ge(60)
        & pd.to_numeric(active["LIQUIDITY_MED20_CR"], errors="coerce").ge(0.25)
    )
    momentum_watch = active.loc[momentum_mask].sort_values(
        ["RADAR_SCORE", "REL_VOL20"], ascending=False
    ).head(15)
    breakout_watch = active.loc[confirmed_breakout_mask].sort_values(
        ["RADAR_SCORE", "REL_VOL20"], ascending=False
    ).head(15)

    # Independent discovery agents form a high-recall union. The ensemble
    # score is a transparent cross-sectional rank, not a trained probability.
    suggestions = build_discovery_ensemble(active, record, limit=50)
    analysis = {
        "asOf": latest_date.strftime("%Y-%m-%d"),
        "marketCap": market_cap_meta,
        "regime": regime,
        "rationale": rationale,
        "breadth": {
            "advancers": advancers, "decliners": decliners, "unchanged": unchanged,
            "advancingPct": advancing_pct, "positive5dPct": positive5_pct,
            "positive20dPct": positive20_pct,
            "median1dPct": pval(latest_ret1.median()) if not latest_ret1.empty else None,
            "median5dPct": pval(latest_ret5.median()) if not latest_ret5.empty else None,
            "median20dPct": pval(latest_ret20.median()) if not latest_ret20.empty else None,
            "dailyIqrPct": daily_iqr,
        },
        "activity": {
            "validRelativeVolumeRows": int(len(volume_history)),
            "volumeExpanding": volume_expanding,
            "volumeExpandingPct": volume_expanding_pct,
            "breakouts": breakout_count,
            "volumeConfirmedBreakouts": confirmed_breakout_count,
        },
        "risk": {
            "thinLiquidityCount": thin_count, "thinLiquidityPct": thin_pct,
            "rowsWithLiquidityHistory": int(active["LIQUIDITY_MED20_CR"].notna().sum()),
            "activeEquities": int(len(active)),
        },
        "observations": observations,
        "momentumWatch": [record(r) for r in momentum_watch.itertuples(index=False)],
        "breakoutWatch": [record(r) for r in breakout_watch.itertuples(index=False)],
    }

    def stats(a,h):
        r=a["FWD"+str(h)].dropna()
        if r.empty:return {"count":0,"mean":None,"median":None,"win":None,"top1":None,"down5":None}
        return {"count":int(len(r)),"mean":float(r.mean()*100),"median":float(r.median()*100),
          "win":float((r>0).mean()*100),"top1":float(a["FWD_TOP1"].mean()*100),
          "down5":float((r<=-.05).mean()*100)}
    # Do not backtest today's AMFI categories against historical sessions:
    # that would introduce survivorship/category look-ahead bias. Re-enable only
    # after point-in-time AMFI constituent snapshots have been ingested.
    backtest=[]
    dates=sorted(df["DATE"].dropna().unique()); ret=active["RET1"].dropna()
    series_counts=df.groupby("SERIES",observed=True)["SYMBOL"].nunique().sort_values(ascending=False).to_dict()
    latest_series={str(k):int(v) for k,v in latest.groupby("SERIES",observed=True)["SYMBOL"].nunique().to_dict().items()}
    liq_counts={str(k):int(v) for k,v in active["LIQUIDITY_BAND"].value_counts().to_dict().items()}
    sme_files=sum(1 for v in manifest.get("sessions",{}).values() if v.get("sme_raw_path"))
    equity_rows = int(df["ASSET_CLASS"].astype(str).str.startswith("Equity").sum())
    non_equity_rows = int((~df["ASSET_CLASS"].astype(str).str.startswith("Equity")).sum())
    unknown_series = {str(k):int(v) for k,v in df.loc[df["ASSET_CLASS"].eq("Other / unclassified")].groupby("SERIES")["SYMBOL"].nunique().to_dict().items()}
    asset_class_counts = {str(k):int(v) for k,v in df.groupby("ASSET_CLASS")["SYMBOL"].nunique().to_dict().items()}
    dup=int(df.duplicated(["DATE","SYMBOL","SERIES"]).sum())
    invalid=int((df["CLOSE_PRICE"].isna()|(df["CLOSE_PRICE"]<=0)).sum())
    mismatch=int((pd.to_datetime(df["EXCHANGE_DATE"],errors="coerce").dt.date!=df["DATE"].dt.date).sum())
    summary={
      "first":pd.Timestamp(dates[0]).strftime("%Y-%m-%d"),"latest":latest_date.strftime("%Y-%m-%d"),
      "sessions":int(df["DATE"].nunique()),"target":int(cov.get("target_sessions",500)),"rows":int(len(df)),
      "symbols":int(df["SYMBOL"].nunique()),"latestSymbols":int(latest["SYMBOL"].nunique()),
      "latestEquitySymbols":int(active["SYMBOL"].nunique()),"equityRows":equity_rows,"nonEquityOrUnclassifiedRows":non_equity_rows,
      "unknownSeries":unknown_series,
      "adv":int((ret>0).sum()),"dec":int((ret<0).sum()),"unch":int((ret==0).sum()),
      "median":None if ret.empty else float(ret.median()*100),"turnover":float(active["TURNOVER_CR"].fillna(0).sum()),
      "g5":int((ret>=.05).sum()),"l5":int((ret<=-.05).sum()),
      "seriesAll":{str(k):int(v) for k,v in series_counts.items()},"seriesLatest":latest_series,
      "assetClassSymbolCounts":asset_class_counts,
      "smRows":int((df["SERIES"]=="SM").sum()),"smeEquityRows":int((df["SERIES"].isin(["SM","ST","SZ"])).sum()),
      "nonEquityLatestSymbols":int(latest.loc[~latest["ASSET_CLASS"].astype(str).str.startswith("Equity"),"SYMBOL"].nunique()),
      "separateSmeFiles":sme_files,
      "rawManifest":int(len(manifest.get("sessions",{}))),"partitions":len(parquet_paths),
      "radarUniverseRows":int(len(active)),
      "duplicates":dup,"badClose":invalid,"dateMismatch":mismatch,
      "buildUtc":datetime.now(timezone.utc).isoformat(),
      "notes":[
        "All Full Bhavcopy series remain in the repository and market-mix totals. The stock Radar uses NSE-recognised equity series only (EQ, BE, BZ, SM, ST, SZ and partly-paid E*/X* series); known non-equity and unclassified instruments are excluded from stock rankings, not deleted.",
        "Equity series classification follows NSE's published series legend. Unknown/other series remain visible in the quality panel pending security-master mapping.",
        "SM, ST and SZ are treated as SME equity series. Separate SME daily archive files were not successfully retrieved in this collection.",
        "The live Radar is restricted to current AMFI Small/Mid-cap main-board EQ/BZ common-equity names; Large Cap, unclassified, SME, BE rights-entitlement ambiguity and non-equity instruments are excluded.",
        "Radar score is a transparent 0–100 discovery heuristic, not a calibrated probability or investment recommendation. Low liquidity is a risk flag, never a positive score bonus.",
        "Independent momentum, breakout, early-volume and turnover-ignition signals are unioned for high-recall discovery; execution suitability is assessed separately by tiers.",
        "Relative volume and turnover compare today's value with the median of the preceding 20 NSE market sessions; at least 10 prior observations are required. Missing security rows are not compressed out of the calendar.",
        "RET5/20/60/120 and FWD1/5/10 use exact NSE market-session endpoints. Forward labels are missing when the required future-session close is absent.",
        "Price returns use unadjusted close prices in this bhavcopy. Splits, bonuses, rights and other corporate actions can distort multi-session labels and require a corporate-action adjustment layer.",
        "Daily OHLCV does not provide bid-ask spread, market impact, queue position or actual execution feasibility.",
        "Industry classification is not in this dataset, so sector rotation is intentionally omitted.",
        "Historical AMFI point-in-time constituents are not yet ingested. Category-specific historical backtests are therefore disabled rather than use today's membership retrospectively.",
        "Suggestions use the latest AMFI-published market-cap classification (30 June 2026 as of this build), exclude Large Cap/unclassified/SME names, and preserve a high-recall six-agent discovery union. This run is research-only: every candidate has paper-trade eligibility disabled. BZ trade-to-trade names are forced to Tier 3.",
        "Live Monitor polls a separately hosted, authorised market-data endpoint. The static GitHub Actions artifact cannot maintain a continuous market-data connection by itself."
      ]}
    def cv(x):return None if pd.isna(x) else float(x*100)
    payload={
      "summary":summary,"daily":daily,
      "radar":[record(r) for r in active.sort_values("RADAR_SCORE",ascending=False).itertuples(index=False)],
      "gainers":latest_records(active,"RET1",False),
      "volume":latest_records(active.dropna(subset=["REL_VOL20"]),"REL_VOL20",False),
      "turnoverLeaders":latest_records(active.dropna(subset=["REL_TURN20"]),"REL_TURN20",False),
      "backtest":backtest,"liquidity":liq_counts,"analysis":analysis,
      "suggestions":suggestions,"marketCap":market_cap_meta,
      "assistantSuggestions":assistant_suggestions,
      "method":{
        "score":"The suggestion list uses an uncalibrated 0–100 cross-sectional ensemble score: average percentile score across triggered independent agents. It is not a probability or expected return. The general Radar browse table retains the legacy indicator score and should not be confused with the suggestion ensemble.",
        "discovery":"High-recall union of six independent agent families: momentum, volume ignition, breakout, turnover ignition, early-reversal price-action proxy and emerging trend. Catalyst feed is not connected; market regime is contextual. Evidence count is the number of triggered deduplicated evidence families (price trend, participation, breakout structure, reversal structure), not non-null columns or correlated sub-signals.",
        "tiers":"Tier 1 Exceptional, Tier 2 Speculative and Tier 3 Radar-only are research-priority labels based on unvalidated heuristic cutoffs, not execution permissions. Research mode disables paper-trade eligibility for every candidate; BZ is always Tier 3.",
        "liquidity":"Very thin < ₹0.25 Cr; Thin ₹0.25–1 Cr; Lower ₹1–5 Cr; Moderate ₹5–20 Cr; Higher ≥ ₹20 Cr, using preceding 20-observation median turnover where available.",
        "backtest":"Disabled for AMFI-category-specific claims until point-in-time historical AMFI constituent snapshots are available. No retrospective use of current membership."
      }}
    # Keep the export human-readable JSON; embed a compact safe copy in the
    # self-contained HTML application to avoid an extra fetch/CORS dependency.
    pretty=json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)
    pretty=pretty.replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    compact=json.dumps(payload,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    compact=compact.replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    (OUT/"dashboard_data.json").write_text(pretty,encoding="utf-8")
    # Preserve the modular dashboard client in dashboard/dashboard_app.js; do not overwrite it with the legacy inline client.
    (OUT/"market_cap_universe.json").write_text(
        json.dumps(market_cap_map, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )
    (OUT/"market_cap_isin_universe.json").write_text(
        json.dumps(market_cap_isin_map, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )
    html=HTML.replace("__DATA__",compact)
    (OUT/"index.html").write_text(html,encoding="utf-8")
    print(json.dumps({"status":"built","sessions":summary["sessions"],"dateRange":[summary["first"],summary["latest"]],
      "rows":summary["rows"],"symbols":summary["symbols"],"latestSymbols":summary["latestSymbols"],
      "duplicateKeys":summary["duplicates"],"badCloseRows":summary["badClose"],"dateMismatches":summary["dateMismatch"],
      "SMSeriesRows":summary["smRows"],"separateSMEArchives":summary["separateSmeFiles"],
      "radarRows":len(payload["radar"]),
      "marketCapMapStatus":market_cap_meta["status"],
      "marketCapMapSymbols":len(market_cap_map),
      "marketCapMapMessage":market_cap_meta["message"],
      "dashboardBytes":(OUT/"index.html").stat().st_size,
      "dashboardAppJsBytes":(OUT/"dashboard_app.js").stat().st_size,
      "dashboardJsonBytes":(OUT/"dashboard_data.json").stat().st_size,
      "backtest":backtest},indent=2))

HTML = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Project Athena · Market Radar</title><style>
:root{color-scheme:dark;--bg:#09121a;--p:#111e29;--p2:#152735;--line:#263b49;--t:#eaf2f6;--m:#90a5b4;--c:#62d8d0;--g:#61c99d;--r:#ec8084;--a:#e9bd72;--panel-gradient:linear-gradient(155deg,#142532,#101b25);--control-bg:#15313b;--chart-bg:#0b1218;--chart-grid:#263945;--chart-grid-strong:#304654;--chart-text:#9ab0bd;--chart-muted:#7f96a4;--chart-up:#61c99d;--chart-down:#ec8084;--chart-marker:#e8c77a;--chart-highlight:#eacb82;--chart-guide:#16b99a;--chart-guide-fill:#0e9f86;--chart-guide-text:#fff;--chart-crosshair:#b7c8d1;--chart-crosshair-fill:#526b79}*{box-sizing:border-box}body{margin:0;background:radial-gradient(1000px 500px at 65% -20%,#1c3b4c 0,transparent 70%),var(--bg);color:var(--t);font:14px/1.5 Inter,system-ui,Arial}header{position:sticky;top:0;z-index:5;background:#09121aeb;backdrop-filter:blur(12px);border-bottom:1px solid var(--line);padding:17px 25px;display:flex;justify-content:space-between;align-items:center}.brand{display:flex;gap:12px;align-items:center}.logo{width:38px;height:38px;border-radius:12px;background:linear-gradient(135deg,var(--c),#4f87ad);display:grid;place-items:center;color:#07131c;font-weight:900;font-size:18px}.brand strong{letter-spacing:.14em;font-size:14px}.sub{display:block;color:var(--m);font-size:10px;text-transform:uppercase;letter-spacing:.12em}.tag{border:1px solid var(--line);border-radius:20px;color:var(--m);font-size:11px;padding:6px 10px}.shell{display:grid;grid-template-columns:205px minmax(0,1fr);min-height:calc(100vh - 73px)}aside{padding:22px 12px;border-right:1px solid var(--line)}.nav-label{font-size:10px;letter-spacing:.16em;color:#6d8493;padding:0 10px 10px}.nav button{width:100%;border:0;text-align:left;padding:11px 10px;border-radius:9px;color:var(--m);background:transparent;font:inherit;cursor:pointer;margin:2px 0}.nav button.active,.nav button:hover{background:#1b303e;color:var(--t)}.nav b{color:var(--c);margin-right:10px}
.si-workspace-head{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;margin-bottom:16px;padding:2px 0 4px}
.si-workspace-head h2{font-size:25px;letter-spacing:-.04em;margin:4px 0}
.si-workspace-head p{color:var(--m);font-size:11px;margin:0;max-width:760px}
.si-tabs{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:9px;margin:0 0 16px}
.si-tab{display:flex;align-items:center;gap:11px;min-width:0;width:100%;padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:#101e29;color:var(--m);text-align:left;cursor:pointer;font:inherit;transition:background .15s,border-color .15s,color .15s}
.si-tab:hover{background:#172b38;color:var(--t);border-color:#355466}
.si-tab.active{background:#1b303e;border-color:#3a6875;color:var(--t);box-shadow:inset 0 0 0 1px #244d57}
.si-tab-index{display:grid;place-items:center;flex:0 0 30px;height:30px;border-radius:8px;background:#18333b;color:var(--c);font-size:11px;font-weight:750}
.si-tab-copy{display:flex;flex-direction:column;gap:3px;min-width:0}
.si-tab-copy strong{font-size:12px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.si-tab-copy small{font-size:9px;color:#7f96a4;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.si-pane{display:none;min-width:0}
.si-pane.active{display:block}
.shell{grid-template-columns:205px minmax(0,1fr)}
main{min-width:0}
.si-workspace-head,.si-tabs,.si-panes,.si-pane{min-width:0;max-width:100%}
.si-tabs{grid-template-columns:repeat(5,minmax(0,1fr))}
#stock-intelligence-panes{width:100%;min-width:0;max-width:100%}
#trade-filter{width:100%;min-width:0;max-width:100%}
#trade-filter .cards{grid-template-columns:repeat(5,minmax(0,1fr))}
#tf-table{display:block;width:100%;max-width:100%;min-width:0;overflow-x:auto;overflow-y:auto;overscroll-behavior-x:contain}
#tf-table table{width:100%;min-width:760px;max-width:none;table-layout:fixed;white-space:normal}
#tf-table th,#tf-table td{white-space:normal;overflow-wrap:anywhere;word-break:normal;vertical-align:top}
#tf-table th:nth-child(1),#tf-table td:nth-child(1){width:13%}
#tf-table th:nth-child(2),#tf-table td:nth-child(2){width:15%}
#tf-table th:nth-child(3),#tf-table td:nth-child(3){width:7%}
#tf-table th:nth-child(4),#tf-table td:nth-child(4){width:12%}
#tf-table th:nth-child(5),#tf-table td:nth-child(5){width:15%}
#tf-table th:nth-child(6),#tf-table td:nth-child(6){width:38%}
.consensus-ml-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px}
.consensus-model{background:#101e29;border:1px solid var(--line);border-radius:9px;padding:12px;min-width:0}
.consensus-model strong{display:block;font-size:12px;margin-bottom:5px}
.consensus-model span{font-size:10px;color:var(--m);line-height:1.5;display:block}
#consensus-table table{width:100%;min-width:900px;table-layout:auto}
#consensus-table th,#consensus-table td{white-space:nowrap}
#consensus-table td:first-child{font-weight:700}
.consensus-rank{color:var(--c);font-weight:800}
.consensus-support{display:inline-block;border:1px solid #35586a;border-radius:12px;padding:2px 7px;font-size:9px}
@media(max-width:1050px){.si-tabs{grid-template-columns:repeat(2,minmax(0,1fr))}.consensus-ml-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:800px){#trade-filter .cards{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:520px){#trade-filter .cards,.consensus-ml-grid{grid-template-columns:1fr}}
@media(max-width:1050px){.si-tabs{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:700px){.si-workspace-head{display:block}.si-workspace-head>.pill{display:inline-flex;margin-top:9px}.si-tabs{gap:7px}.si-tab{padding:10px}.si-tab-copy strong{font-size:11px}.si-tab-copy small{font-size:8px}}
@media(max-width:420px){.si-tabs{grid-template-columns:repeat(2,minmax(0,1fr))}.si-tab{gap:7px;padding:9px 7px}.si-tab-index{flex-basis:26px;height:26px}.si-tab-copy strong{font-size:10px}}.side{margin:24px 6px;border:1px solid var(--line);border-radius:10px;padding:12px;color:var(--m);font-size:10px}main{min-width:0;padding:25px 28px 45px;max-width:1550px;width:100%;margin:auto}.section{display:none}.section.active{display:block}.head{display:flex;justify-content:space-between;align-items:end;gap:12px;margin-bottom:18px}.eyebrow{color:var(--c);font-size:10px;letter-spacing:.16em;font-weight:700}.head h2{font-size:25px;letter-spacing:-.04em;margin:4px 0}.head p{color:var(--m);font-size:11px;margin:0}.cards{display:grid;grid-template-columns:repeat(5,1fr);gap:11px;margin-bottom:14px}.card,.panel{background:linear-gradient(155deg,#142532,#101b25);border:1px solid var(--line);border-radius:12px;box-shadow:0 12px 30px #0002}.card{padding:14px;min-height:96px}.label{color:var(--m);font-size:10px}.value{font-size:23px;font-weight:750;margin:6px 0 2px;letter-spacing:-.04em}.hint{color:#778e9e;font-size:10px}.pos{color:var(--g)!important}.neg{color:var(--r)!important}.warn{color:var(--a)!important}.grid2{display:grid;grid-template-columns:1.4fr 1fr;gap:13px;margin-bottom:13px}.panel{padding:16px;min-width:0}.panel h3{font-size:12px;margin:0}.desc{font-size:10px;color:var(--m);margin-top:2px}.panel-head{display:flex;justify-content:space-between;gap:10px;align-items:center;margin-bottom:12px}.chart{height:220px;width:100%;display:block}.legend{font-size:10px;color:var(--m)}.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin:0 5px 0 10px}.barlist{display:grid;gap:10px}.barrow{display:grid;grid-template-columns:120px 1fr 44px;gap:9px;align-items:center;font-size:10px;color:var(--m)}.barbg{height:7px;background:#263945;border-radius:9px;overflow:hidden}.barfill{height:100%;background:linear-gradient(90deg,#397c9d,var(--c))}.tablewrap{overflow:auto;max-height:560px;border:1px solid var(--line);border-radius:9px}table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:10px}th{position:sticky;top:0;background:#1a2b38;color:#a9bdc9;padding:10px 8px;text-align:right}td{text-align:right;padding:9px 8px;border-top:1px solid #263945;color:#dce7ed}th:first-child,td:first-child{text-align:left}tr:hover td{background:#1c303c}.symbol{font-weight:700}.series{font-size:9px;color:#9ab7c8;border:1px solid #375266;border-radius:4px;padding:1px 4px;margin-left:4px}.score{background:#16403d;color:#85e1d3;padding:3px 6px;border-radius:5px;font-weight:700}.pill{display:inline-block;border:1px solid var(--line);border-radius:20px;padding:5px 9px;color:var(--m);font-size:10px}.notice{background:#2b2519;border:1px solid #685735;border-radius:9px;padding:12px 14px;color:#ebd09a;font-size:11px;margin-bottom:13px}.filters,.controls{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:11px}.filters input,.filters select,.controls select{background:#101f2a;color:var(--t);border:1px solid var(--line);border-radius:8px;padding:9px;font:inherit;font-size:11px}.filters input{min-width:190px}.stat{display:flex;justify-content:space-between;gap:14px;border-bottom:1px solid var(--line);padding:9px 0;color:var(--m);font-size:10px}.stat strong{color:var(--t)}.btgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.bt{border:1px solid var(--line);border-radius:10px;background:#101e29;padding:13px}.bt h4{margin:0 0 8px;font-size:11px}.big{font-size:22px;font-weight:750}.fine{font-size:10px;color:#778b99;line-height:1.6;margin-top:12px}.tabbtn{border:0;background:transparent;color:var(--c);cursor:pointer;font:inherit;font-size:10px}footer{margin-top:16px;color:#708594;font-size:10px}
@media(max-width:1000px){.cards{grid-template-columns:repeat(3,1fr)}.grid2{grid-template-columns:1fr}.btgrid{grid-template-columns:1fr}}@media(max-width:700px){header{padding:13px}.shell{display:block}aside{position:sticky;top:71px;background:#0a141d;z-index:4;padding:6px;border-right:0;border-bottom:1px solid var(--line);overflow:auto}.nav{display:flex;min-width:max-content}.nav-label,.side{display:none}.nav button{width:auto;font-size:10px;padding:8px}.cards{grid-template-columns:repeat(2,1fr)}main{padding:16px 11px}.head{display:block}.controls{margin-top:10px}}

.pager{display:flex;justify-content:flex-end;align-items:center;gap:10px;margin:10px 2px 0;color:var(--m);font-size:10px}
.pager button{background:#10202b;border:1px solid var(--line);color:var(--t);padding:7px 12px;border-radius:7px;cursor:pointer}
.pager button:disabled{opacity:.35;cursor:not-allowed}
#radartable tbody tr{cursor:pointer}
#radartable tbody tr:hover td{background:#203947}
.detail-dialog{width:min(760px,calc(100vw - 28px));max-height:85vh;overflow:auto;background:#101e29;color:var(--t);border:1px solid #3a5869;border-radius:16px;padding:20px;box-shadow:0 24px 90px #0009}
.detail-dialog::backdrop{background:#02080dcc;backdrop-filter:blur(5px)}
.dialog-head{display:flex;justify-content:space-between;align-items:flex-start;gap:14px;margin-bottom:15px}
.dialog-head h3{margin:3px 0 0;font-size:22px}
.dialog-head button{background:#203543;color:var(--t);border:1px solid var(--line);border-radius:8px;padding:7px 11px;cursor:pointer}
.detail-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}
.detail-item{background:#172a37;border:1px solid #29404e;border-radius:9px;padding:10px;min-width:0}
.detail-item span{display:block;color:var(--m);font-size:9px;margin-bottom:5px}
.detail-item strong{font-size:13px;overflow-wrap:anywhere}
.dialog-note{color:var(--m);font-size:10px;line-height:1.6;margin:14px 0 0}
@media(max-width:600px){.detail-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.detail-dialog{padding:14px}}

.live-status{display:flex;align-items:center;gap:8px;border:1px solid var(--line);border-radius:20px;padding:6px 10px;font-size:10px;color:var(--m)}
.live-dot{width:7px;height:7px;border-radius:50%;background:#e9bd72;display:inline-block}
.live-status.connected .live-dot{background:#61c99d;box-shadow:0 0 10px #61c99d88}
.live-status.stale .live-dot{background:#ec8084}
.suggestion-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:11px}
.suggestion-card{background:linear-gradient(155deg,#142532,#101b25);border:1px solid var(--line);border-radius:11px;padding:13px;min-width:0}
.suggestion-top{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}
.suggestion-card h3{font-size:15px;margin:0}
.suggestion-card p{font-size:10px;color:var(--m);line-height:1.55;margin:9px 0}
.suggestion-meta{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.suggestion-chip{border:1px solid #365063;border-radius:20px;padding:4px 7px;color:#b8cbd5;font-size:9px}
.suggestion-risk{color:var(--a);font-size:9px;margin-top:8px}
.live-actions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.live-actions button{background:#15313b;border:1px solid #355567;border-radius:8px;color:var(--t);padding:8px 12px;cursor:pointer}
@media(max-width:700px){.suggestion-grid{grid-template-columns:1fr}}

:root{
 --panel-gradient:linear-gradient(155deg,#142532,#101b25);
 --control-bg:#15313b;--chart-bg:#0b1218;--chart-grid:#263945;
 --chart-grid-strong:#304654;--chart-text:#9ab0bd;--chart-muted:#7f96a4;
 --chart-up:#61c99d;--chart-down:#ec8084;--chart-marker:#e8c77a;
 --chart-highlight:#eacb82;--chart-guide:#16b99a;--chart-guide-fill:#0e9f86;
 --chart-guide-text:#ffffff;--chart-crosshair:#b7c8d1;--chart-crosshair-fill:#526b79;
}
html[data-theme="light"]{
 color-scheme:light;
 --bg:#f3f6f8;--p:#ffffff;--p2:#eef2f5;--line:#d8e1e7;--t:#1c2a34;
 --m:#61727e;--c:#087e8b;--g:#16845b;--r:#c44953;--a:#93651d;
 --panel-gradient:linear-gradient(155deg,#ffffff,#f7f9fb);
 --control-bg:#f3f6f8;--chart-bg:#fbfcfd;--chart-grid:#e1e7eb;
 --chart-grid-strong:#cbd5dc;--chart-text:#536571;--chart-muted:#6d7d88;
 --chart-up:#16845b;--chart-down:#c44953;--chart-marker:#9a6a12;
 --chart-highlight:#a16d13;--chart-guide:#087e8b;--chart-guide-fill:#087e8b;
 --chart-guide-text:#ffffff;--chart-crosshair:#82929c;--chart-crosshair-fill:#536571;
}
html[data-theme="light"] body{background:linear-gradient(180deg,#ffffff 0,#f3f6f8 520px);color:var(--t)}
html[data-theme="light"] header{background:rgba(255,255,255,.94);border-bottom-color:var(--line);box-shadow:0 2px 12px rgba(31,48,61,.05)}
html[data-theme="light"] aside{background:#f8fafb;border-right-color:var(--line)}
html[data-theme="light"] .card,
html[data-theme="light"] .panel,
html[data-theme="light"] .suggestion-card,
html[data-theme="light"] .consensus-model,
html[data-theme="light"] .bt,
html[data-theme="light"] .detail-item{background:var(--panel-gradient);border-color:var(--line);box-shadow:0 7px 22px rgba(33,53,67,.055)}
html[data-theme="light"] .nav button.active,
html[data-theme="light"] .nav button:hover{background:#e8eff3;color:var(--t)}
html[data-theme="light"] .si-tab{background:#ffffff;color:var(--m);border-color:var(--line)}
html[data-theme="light"] .si-tab:hover{background:#f1f6f8;color:var(--t);border-color:#b7cbd4}
html[data-theme="light"] .si-tab.active{background:#eaf3f5;color:#173b44;border-color:#a9c7ce;box-shadow:inset 0 0 0 1px #c6dce1}
html[data-theme="light"] .si-tab-index{background:#e2f0f1;color:#087e8b}
html[data-theme="light"] .si-tab-copy small{color:#687984}
html[data-theme="light"] .side{background:#ffffff;border-color:var(--line)}
html[data-theme="light"] .filters input,
html[data-theme="light"] .filters select,
html[data-theme="light"] .controls select{background:#ffffff;color:var(--t);border-color:var(--line)}
html[data-theme="light"] th{background:#eaf0f3;color:#42535e}
html[data-theme="light"] td{color:#273640;border-top-color:#e1e7eb}
html[data-theme="light"] tr:hover td{background:#f0f5f7}
html[data-theme="light"] .tablewrap{border-color:var(--line)}
html[data-theme="light"] .pill,
html[data-theme="light"] .tag,
html[data-theme="light"] .live-status{color:#536571;border-color:var(--line);background:#ffffff}
html[data-theme="light"] .notice{background:#fff8e8;border-color:#e7d7ad;color:#72541a}
html[data-theme="light"] .detail-dialog{background:#ffffff;color:var(--t);border-color:var(--line);box-shadow:0 24px 90px rgba(24,43,56,.22)}
html[data-theme="light"] .detail-dialog::backdrop{background:rgba(29,46,58,.35)}
html[data-theme="light"] .detail-item{background:#f5f8fa}
html[data-theme="light"] .dialog-note,
html[data-theme="light"] .fine,
html[data-theme="light"] footer{color:#61727e}
html[data-theme="light"] .pager button,
html[data-theme="light"] .live-actions button{background:#ffffff;color:var(--t);border-color:var(--line)}
html[data-theme="light"] .series{color:#526976;border-color:#c9d7de}
html[data-theme="light"] .score{background:#e1f2ec;color:#17694d}
.header-actions{display:flex;align-items:center;justify-content:flex-end;gap:10px;min-width:0}
#themeToggle{display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:34px;padding:7px 12px;border:1px solid var(--line);border-radius:9px;background:var(--control-bg);color:var(--t);font:inherit;font-size:11px;font-weight:650;cursor:pointer;white-space:nowrap}
#themeToggle:hover{filter:brightness(1.08)}
#themeToggle:focus-visible{outline:2px solid var(--c);outline-offset:2px}
@media(max-width:520px){header{gap:10px;padding:11px}.header-actions{gap:6px;flex-wrap:wrap}.tag{font-size:9px;padding:5px 7px}#themeToggle{font-size:10px;padding:6px 8px;min-height:31px}.brand strong{font-size:12px}.brand .sub{font-size:8px}}
.sc-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.sc-status{display:flex;flex-direction:column;gap:6px;min-height:100px}.sc-status strong{font-size:13px}.sc-status span{font-size:10px;color:var(--m);line-height:1.5}.sc-status.good{border-color:#326b59}.sc-status.good strong{color:var(--g)}.sc-status.warn{border-color:#685735}.sc-status.warn strong{color:var(--a)}.sc-status.bad{border-color:#75454a}.sc-status.bad strong{color:var(--r)}.sc-run{display:inline-block;padding:3px 7px;border-radius:12px;background:#263945;color:var(--m);font-size:9px}.sc-run.success{color:var(--g);background:#163a31}.sc-run.failure,.sc-run.cancelled{color:var(--r);background:#40262b}.sc-run.in_progress,.sc-run.queued{color:var(--a);background:#3d321e}#system-control button{background:#18333b;border:1px solid #35586a;color:var(--t);border-radius:8px;padding:8px 11px;cursor:pointer;font:inherit;font-size:10px}#system-control button:disabled{opacity:.6;cursor:wait}@media(max-width:700px){.sc-grid{grid-template-columns:1fr}#system-control .head{display:block}#system-control .head>div:last-child{margin-top:10px}}</style></head><body>
<header><div class="brand"><div class="logo">A</div><div><strong>PROJECT ATHENA</strong><span class="sub">Historical market intelligence</span></div></div><div class="header-actions"><button id="themeToggle" type="button" aria-label="Switch to light mode" aria-pressed="false">☀ Light mode</button><span class="tag" id="datetag">Loading dataset…</span></div></header>
<div class="shell"><aside><div class="nav-label">RESEARCH WORKSPACE</div><nav class="nav"><button class="active" data-tab="overview"><b>01</b> Overview</button><button data-tab="live"><b>02</b> Live Monitor</button><button data-tab="stock-intelligence" aria-controls="stock-intelligence"><b>03</b> Stock Intelligence</button><button data-tab="activity"><b>04</b> Volume & Activity</button><button data-tab="backtest"><b>05</b> Historical Test</button><button data-tab="quality"><b>06</b> Data Quality</button><button data-tab="performance"><b>07</b> Model Performance</button><button data-tab="watchlist"><b>08</b> Watchlist</button><button data-tab="system-control"><b>09</b> Command Center</button></nav><div class="side">Discovery-first system. Scores are heuristic rankings, not probabilities or trading instructions.</div></aside>
<main>
<section class="section active" id="overview"><div class="head"><div><div class="eyebrow">01 / MARKET PULSE</div><h2>Market overview</h2><p id="daterange"></p></div></div><div class="cards" id="kpis"></div>
<div class="grid2"><div class="panel"><div class="panel-head"><div><h3>Market breadth · daily</h3><div class="desc">Advancers vs decliners · last 100 sessions</div></div></div><canvas id="breadth" class="chart"></canvas><div class="legend"><i class="dot" style="background:#61c99d"></i>Advancers <i class="dot" style="background:#ec8084"></i>Decliners</div></div><div class="panel"><div class="panel-head"><div><h3>Latest series mix</h3><div class="desc">Unique symbols by series</div></div></div><div id="seriesbars" class="barlist"></div></div></div>
<div class="grid2"><div class="panel"><div class="panel-head"><div><h3>Turnover regime</h3><div class="desc">Aggregate reported turnover · ₹ crore</div></div></div><canvas id="turnover" class="chart"></canvas></div><div class="panel"><h3>Latest extremes</h3><div id="extremes"></div></div></div>
<div class="panel"><div class="panel-head"><div><h3>Latest-session gainers</h3><div class="desc">Observed moves, not predictions</div></div><button class="tabbtn" onclick="tab('radar')">Open Radar →</button></div><div id="gainers"></div></div></section>

<section class="section" id="live">
<div class="head"><div><div class="eyebrow">02 / MARKET STREAM</div><h2>Live market monitor</h2><p>Continuous refresh from an authorised server-side market-data feed.</p></div><span class="live-status" id="liveState"><i class="live-dot"></i><span id="liveStateText">FEED NOT CONNECTED</span></span></div>
<div class="cards" id="liveKpis">
<div class="card"><div class="label">Live instruments</div><div class="value">—</div><div class="hint">Waiting for market feed</div></div>
<div class="card"><div class="label">Top observed move</div><div class="value">—</div><div class="hint">No live quote received</div></div>
<div class="card"><div class="label">Feed source</div><div class="value" style="font-size:15px">Not configured</div><div class="hint">Provider credentials stay server-side</div></div>
<div class="card"><div class="label">Last update</div><div class="value" style="font-size:15px">—</div><div class="hint">No live timestamp</div></div>
<div class="card"><div class="label">Refresh cycle</div><div class="value">45 sec</div><div class="hint">NSE CM Market informational cache</div></div>
</div>
<div class="notice" id="liveNotice">NSE CM Market delayed informational snapshots are used for the native focus list. Quotes are display-only, never feed into model scoring, and do not certify trade execution or order-book depth.</div>
<div class="panel"><div class="panel-head"><div><h3>Small-/Mid-cap live movers</h3><div class="desc">The backend must apply the AMFI Small/Mid-cap universe gate before returning quotes.</div></div><div class="live-actions"><span class="pill" id="liveChecked">Not checked yet</span><button id="refreshLive" type="button">Refresh now ↻</button></div></div><div id="liveTable" class="fine">Waiting for an authorised live-data endpoint. No prices are being simulated.</div></div>
<div class="fine">Expected server response: connected status, source, feed mode, timestamp, and quote rows. A stale or disconnected feed is always labelled. This static dashboard artifact does not host a persistent WebSocket itself.</div>
</section>
<section class="section" id="stock-intelligence">
<div class="si-workspace-head"><div><div class="eyebrow">03 / UNIFIED RESEARCH WORKSPACE</div><h2>Stock Intelligence</h2><p>One workspace for market diagnosis, broad discovery, candidate prioritisation and independent execution checks. Each analytical engine retains its own data, scoring and decision rules.</p></div><span class="pill">5 research views · separate engines</span></div>
<div class="si-tabs" id="stock-intelligence-tabs" role="tablist" aria-label="Stock Intelligence modules">
<button type="button" class="si-tab active" id="si-tab-suggestions" data-si-tab="suggestions" role="tab" aria-selected="true" aria-controls="suggestions" tabindex="0"><span class="si-tab-index">01</span><span class="si-tab-copy"><strong>Suggestions</strong><small>Agent signals and shortlist</small></span></button>
<button type="button" class="si-tab" id="si-tab-analysis" data-si-tab="analysis" role="tab" aria-selected="false" aria-controls="analysis" tabindex="-1"><span class="si-tab-index">02</span><span class="si-tab-copy"><strong>Market Analysis</strong><small>Regime, breadth and risk</small></span></button>
<button type="button" class="si-tab" id="si-tab-radar" data-si-tab="radar" role="tab" aria-selected="false" aria-controls="radar" tabindex="-1"><span class="si-tab-index">03</span><span class="si-tab-copy"><strong>Exceptional Radar</strong><small>Broad-universe discovery</small></span></button>
<button type="button" class="si-tab" id="si-tab-trade-filter" data-si-tab="trade-filter" role="tab" aria-selected="false" aria-controls="trade-filter" tabindex="-1"><span class="si-tab-index">04</span><span class="si-tab-copy"><strong>Trade Filter</strong><small>Independent execution safety</small></span></button>
<button type="button" class="si-tab" id="si-tab-consensus" data-si-tab="consensus" role="tab" aria-selected="false" aria-controls="consensus" tabindex="-1"><span class="si-tab-index">05</span><span class="si-tab-copy"><strong>Consensus Ranking</strong><small>Censored mean rank across active engines</small></span></button>
</div>
<div class="si-panes" id="stock-intelligence-panes">
<section class="si-pane active" id="suggestions" role="tabpanel" aria-labelledby="si-tab-suggestions" aria-hidden="false">
<div class="head"><div><div class="eyebrow">03 / RESEARCH SHORTLIST</div><h2>Athena suggestions</h2><p>Evidence-based Small-/Mid-cap candidates for further review, prioritised for unusual-gainer discovery.</p></div><span class="pill" id="suggestionDate"></span></div>
<div class="notice" id="suggestionNotice">Suggestions are screened from the latest verified end-of-day data. They are not intraday live calls, calibrated probabilities, or guaranteed gainers. Large-cap and unclassified securities are excluded.</div>
<div class="cards" id="suggestionKpis"></div>
<div class="panel" style="margin-bottom:13px"><div class="panel-head"><div><h3>ChatGPT morning forecast</h3><div class="desc">Frozen candidates from the 08:00 Daily Equity Setups run.</div></div><span class="pill" id="assistantSuggestionStatus">No forecast published</span></div><div id="assistantSuggestionSummary" class="fine">The assistant forecast will appear here after the scheduled 08:00 run publishes its structured output.</div><div id="assistantSuggestionList" class="suggestion-grid" style="margin-top:12px"></div></div>
<div class="panel" style="margin-bottom:13px"><div class="panel-head"><div><h3>Athena experimental model forecast</h3><div class="desc">Machine-learned next-session intraday estimates, separated from discovery rankings and execution checks.</div></div><span class="pill" id="researchPredictionStatus">Awaiting model run</span></div><div id="researchPredictionSummary" class="fine">The experimental research model will appear after its chronological training and forecast job completes.</div><div class="cards" id="researchPredictionKpis" style="margin-top:12px"></div><div id="researchPredictionTable" class="tablewrap" style="margin-top:12px"></div><div id="researchPredictionNote" class="fine" style="margin-top:10px">Research-only. No entry price, stop-loss price or paper-trade approval is inferred before the NSE open.</div></div>
<div class="panel"><div class="panel-head"><div><h3>Athena independent signal screen</h3><div class="desc">Momentum continuation and volume-confirmed breakout evidence.</div></div><span class="pill">Small + Mid Cap only</span></div><div id="suggestionList" class="suggestion-grid"></div></div>
<div class="fine" id="suggestionMethod"></div>
</section>

<section class="si-pane" id="analysis" role="tabpanel" aria-labelledby="si-tab-analysis" aria-hidden="true"><div class="head"><div><div class="eyebrow">02 / MARKET DIAGNOSIS</div><h2>Market analysis</h2><p>Rule-based interpretation of participation, trend, activity and liquidity.</p></div><span class="pill" id="analysisDate"></span></div><div class="notice" id="analysisRegime"></div><div class="cards" id="analysisKpis"></div><div class="grid2"><div class="panel"><h3>What stands out</h3><div id="analysisObservations"></div></div><div class="panel"><h3>Participation & risk</h3><div id="analysisRisk"></div></div></div><div class="grid2"><div class="panel"><h3>Momentum watchlist</h3><div class="desc">Positive 1D and 5D returns, relative volume ≥ 1.5×, Radar score ≥ 60 and trailing median turnover ≥ ₹0.25 Cr.</div><div id="analysisMomentum" style="margin-top:12px"></div></div><div class="panel"><h3>Breakout watchlist</h3><div class="desc">Close above prior 20-session high, relative volume ≥ 1.5× and trailing median turnover ≥ ₹0.25 Cr.</div><div id="analysisBreakouts" style="margin-top:12px"></div></div></div><div class="fine">These are transparent screening rules, not forecasts or buy/sell signals. Thin liquidity, corporate actions, price limits and execution costs can invalidate an attractive-looking setup.</div></section>

<section class="si-pane" id="radar" role="tabpanel" aria-labelledby="si-tab-radar" aria-hidden="true"><div class="head"><div><div class="eyebrow">03 / HIGH-RECALL DISCOVERY</div><h2>Exceptional-mover Radar</h2><p>Transparent 0–100 heuristic ranking, retaining thin-liquidity and SME names.</p></div></div><div class="notice">High discovery rank is not a calibrated probability. Thin liquidity is a risk annotation, not evidence of an executable trade. This table is a historical snapshot for <span id="radardate"></span>.</div><div class="filters">
<input id="search" placeholder="Search symbol" autocomplete="off">
<select id="rs"><option value="all">All equity series</option><option>EQ</option><option>BE</option><option>BZ</option><option>SM</option><option>ST</option><option>SZ</option><option value="other">Other equity series</option></select>
<select id="liq"><option value="all">All liquidity bands</option><option>Very thin</option><option>Thin</option><option>Lower liquidity</option><option>Moderate</option><option>Higher liquidity</option><option>Insufficient history</option></select>
<select id="discovery"><option value="all">All discovery groups</option><option>SME focus</option><option>Very thin liquidity</option><option>Thin liquidity</option><option>Lower-liquidity focus</option><option>Broader equity universe</option></select>
<select id="minscore"><option value="0">Any Radar score</option><option value="50">Score ≥ 50</option><option value="60">Score ≥ 60</option><option value="70">Score ≥ 70</option><option value="80">Score ≥ 80</option><option value="90">Score ≥ 90</option></select>
<select id="minvol"><option value="0">Any relative volume</option><option value="1.5">Relative volume ≥ 1.5×</option><option value="2">Relative volume ≥ 2×</option><option value="3">Relative volume ≥ 3×</option><option value="5">Relative volume ≥ 5×</option></select>
<select id="rset"><option value="radar">Composite Radar score</option><option value="gainers">Daily gainers</option></select>
<select id="sortBy" aria-label="Sort results"><option value="score">Sort: Radar score</option><option value="ret1">1D return</option><option value="ret5">5D return</option><option value="ret20">20D return</option><option value="relVol">Relative volume</option><option value="relTurn">Relative turnover</option><option value="delivery">Delivery percentage</option><option value="turnover">Turnover</option><option value="close">Last close</option></select>
<select id="sortOrder" aria-label="Sort direction"><option value="desc">High → low</option><option value="asc">Low → high</option></select>
<select id="pageSize" aria-label="Rows per page"><option value="100">100 rows</option><option value="250">250 rows</option><option value="500">500 rows</option><option value="all">All rows</option></select>
<button type="button" class="pill" id="resetFilters">Reset filters</button>
<button type="button" class="pill" id="csvExport">Export filtered CSV ↓</button>
<button type="button" class="pill" id="jsonExport">Export filtered JSON ↓</button>
<span class="pill" id="radarCount" aria-live="polite">0 results</span>
</div><div class="desc" style="margin:0 0 8px">Click any result row to inspect its complete signal and liquidity breakdown.</div><div id="radartable"></div><div id="pager" class="pager" aria-live="polite"></div><div class="fine">Score weights: daily return percentile 22; 5-session return percentile 18; relative volume 20; 20-session breakout 15; delivery premium 10; turnover acceleration 10; low-liquidity discovery emphasis 5. These weights are research heuristics, not trained predictive probabilities.</div></section>
<section class="si-pane" id="consensus" role="tabpanel" aria-labelledby="si-tab-consensus" aria-hidden="true">
<div class="head"><div><div class="eyebrow">07 / MODEL CONSENSUS</div><h2>Consensus Ranking</h2><p>Equal-weight rank aggregation across active engines. Missing Top-50 entries receive a censored penalty of 51, not an invented actual rank; observed mean is retained separately. Lower censored mean is better.</p></div><span class="pill" id="consensus-date">Loading ranking snapshot…</span></div>
<div class="notice" id="consensus-notice">Loading the latest verified shadow rankings. Model agreement is not a probability or calibrated forecast.</div>
<div class="cards" id="consensus-kpis"></div>
<div class="panel" style="margin-bottom:13px"><div class="panel-head"><div><h3>Corroborated cumulative ranking</h3><div class="desc">Candidates supported by at least two existing ranking engines and the existing evidence-family gate.</div></div><span class="pill" id="consensus-count">—</span></div>
<div class="filters"><input id="consensus-search" placeholder="Search symbol" autocomplete="off"><select id="consensus-support"><option value="all">All model support</option><option value="3">All 3 rankers</option><option value="2">2 of 3 rankers</option></select><select id="consensus-order"><option value="mean">Censored mean rank · best first</option><option value="spread">Lowest rank dispersion</option><option value="symbol">Symbol A–Z</option></select></div>
<div id="consensus-table" class="tablewrap" style="max-height:620px"></div></div>
<div class="panel"><div class="panel-head"><div><h3>ML challenger availability</h3><div class="desc">These models are not assigned artificial ranks when no released trained output is available.</div></div><span class="pill">Separate from 3 active rankers</span></div><div id="consensus-ml-status" class="consensus-ml-grid"></div></div>
<div class="fine" id="consensus-limitations"></div>
</section>
</div>
</section>
<section class="section" id="activity"><div class="head"><div><div class="eyebrow">04 / ABNORMAL ACTIVITY</div><h2>Volume & turnover scanner</h2><p>Equity securities compared with their own preceding 20 NSE market sessions.</p></div></div><div class="grid2"><div class="panel"><h3>Relative volume leaders</h3><div class="desc">Today's quantity / trailing 20-session median quantity</div><div id="voltable" style="margin-top:12px"></div></div><div class="panel"><h3>Turnover acceleration</h3><div class="desc">Today's turnover / trailing 20-session median turnover</div><div id="turntable" style="margin-top:12px"></div></div></div><div class="notice">A ratio above 1× means activity exceeded its own baseline. At least 10 prior observations are required. Corporate actions, float changes and listing lifecycle can still affect comparability.</div></section>
<section class="section" id="backtest"><div class="head"><div><div class="eyebrow">05 / OUTCOME VALIDATION</div><h2>Historical Radar diagnostics</h2><p>Historical top-5% Radar selections vs the full eligible universe.</p></div></div><div class="notice">Initial diagnostic only. No fees, slippage, spreads, market impact, circuit locks or execution constraints are modelled. This is not a validated deployable strategy.</div><div class="btgrid" id="btcards"></div><div class="panel" style="margin-top:13px"><h3>Comparison table</h3><div id="bttable" style="margin-top:10px"></div><div class="fine">For each historical session, take the top 5% of Radar scores and measure subsequent compounded 1-, 5- and 10-session returns. The final incomplete forward horizons are naturally excluded.</div></div></section>
<section class="section" id="quality"><div class="head"><div><div class="eyebrow">06 / PROVENANCE & LIMITATIONS</div><h2>Data quality</h2><p>Coverage and validation details for the underlying official NSE Full Bhavcopy collection.</p></div></div><div class="cards" id="qkpis"></div><div class="grid2"><div class="panel"><h3>Historical series distribution</h3><div class="desc">Unique symbols per reported NSE series</div><div id="allseries" class="barlist" style="margin-top:13px"></div></div><div class="panel"><h3>Latest liquidity distribution</h3><div class="desc">Equity universe · trailing median turnover</div><div id="liqbars" class="barlist" style="margin-top:13px"></div></div></div><div class="grid2"><div class="panel"><h3>Instrument classification</h3><div class="desc">Historical symbol membership by classified instrument type</div><div id="assetbars" class="barlist" style="margin-top:13px"></div></div><div class="panel"><h3>Unclassified NSE series</h3><div class="desc">These remain stored but are excluded from the stock Radar</div><div id="unknownbars" class="barlist" style="margin-top:13px"></div></div></div><div class="panel"><h3>Integrity checks</h3><div id="integrity"></div></div><div class="panel" style="margin-top:13px"><h3>Known gaps & methodology</h3><div id="notes"></div></div></section>

<section class="section" id="performance">
  <div class="head">
    <div><div class="eyebrow">07 / MODEL VALIDATION</div><h2>Daily model performance</h2>
      <p>Frozen end-of-day rankings matched against later verified NSE exchange-session closes.</p>
    </div>
    <span class="pill" id="performanceAsOf">Awaiting scorecard</span>
  </div>
  <div class="notice">This scorecard measures what each frozen ranker actually selected and what happened afterwards. Returns are currently raw and unadjusted; they are not trading P&amp;L, corporate-action-adjusted returns, or calibrated probability scores.</div>
  <div class="cards" id="performanceKpis">
    <div class="card"><div class="label">Forecast dates</div><div class="value">—</div><div class="hint">Frozen daily snapshots</div></div>
    <div class="card"><div class="label">Latest market session</div><div class="value">—</div><div class="hint">Verified NSE close</div></div>
    <div class="card"><div class="label">Matured scorecard rows</div><div class="value">—</div><div class="hint">Model × Top-K × horizon</div></div>
    <div class="card"><div class="label">Return basis</div><div class="value" style="font-size:15px">Raw</div><div class="hint">Corporate actions not adjusted</div></div>
    <div class="card"><div class="label">Prediction status</div><div class="value" style="font-size:15px">Rank-only</div><div class="hint">No calibrated return forecasts</div></div>
  </div>
  <div class="panel" style="margin-bottom:13px">
    <div class="panel-head"><div><h3>Aggregated model scorecard</h3><div class="desc">Top 5 / 10 / 15 / 20; one, five, ten and twenty subsequent NSE sessions.</div></div><span class="pill" id="performanceStatus">Loading</span></div>
    <div id="performanceTable" class="fine">Loading model outcomes…</div>
  </div>
  <div class="grid2">
    <div class="panel"><h3>Latest forecast · outcome maturity</h3><div id="performanceLatest" class="fine">Waiting for daily report.</div></div>
    <div class="panel"><h3>Case studies · ranker inclusion</h3><div id="performanceCases" class="fine">Waiting for daily report.</div></div>
  </div>
  <div class="panel" style="margin-top:13px"><h3>Methodology and limitations</h3><div id="performanceLimitations" class="fine">Scorecard metrics will be displayed with their data-quality limitations.</div></div>
</section>

<section class="section" id="watchlist">
  <div class="head">
    <div><div class="eyebrow">08 / PERSONAL MARKET TRACKER</div><h2>Watchlist</h2>
      <p>Save Athena discoveries or add any verified Small/Mid-cap NSE EQ/BZ Radar instrument. Select a saved stock to open its chart.</p>
    </div>
    <span class="pill"><strong id="watchlist-count">0</strong>&nbsp; saved stocks</span>
  </div>
  <div id="watchlist-alert" class="watchlist-alert" role="alert" aria-live="assertive" hidden></div>
    <div class="panel" style="margin-bottom:13px">
    <div class="panel-head"><div><h3>Watchlist performance</h3><div class="desc">NSE daily session changes, volume and distance to verified daily support/resistance.</div></div>
      <div class="watchlist-chart-controls"><span class="pill" id="watchlist-performance-asof">Not refreshed</span><button type="button" id="watchlist-performance-refresh">Refresh performance ↻</button></div>
    </div>
        <div class="cards" id="watchlist-performance-kpis">
      <div class="card"><div class="label">Stocks tracked</div><div class="value">—</div><div class="hint">Saved NSE instruments</div></div>
      <div class="card"><div class="label">Best session move</div><div class="value">—</div><div class="hint">Latest completed session</div></div>
      <div class="card"><div class="label">Strong movers</div><div class="value">—</div><div class="hint">Daily gain ≥ 2%</div></div>
      <div class="card"><div class="label">NSE EOD history coverage</div><div class="value">—</div><div class="hint">Verified daily Bhavcopy histories</div></div>
    </div>
    <div class="tablewrap" style="margin-top:10px">
      <table class="lp-table"><thead><tr><th>Stock</th><th>Daily change</th><th>From open</th><th>Volume</th><th>Vol / 20D avg</th><th>To support</th><th>To resistance</th><th>Bias</th><th>Analysis</th></tr></thead>
        <tbody id="watchlist-performance-rows"><tr><td colspan="9" class="watchlist-empty">Save a stock to begin monitoring its performance.</td></tr></tbody>
      </table>
    </div>
    <div id="watchlist-performance-detail" class="watchlist-performance-detail fine" aria-live="polite">Select Analyse on a stock to inspect its technical evidence, levels, indicators and available news context.</div>
  </div>
  <div class="panel" id="watchlist-eod-review" style="margin-bottom:13px">
    <div class="panel-head"><div><h3>End-of-day review</h3><div class="desc">Why did a saved stock move during the latest completed NSE session?</div></div><span class="pill" id="watchlist-eod-session">Waiting for session close</span></div>
        <div id="watchlist-eod-content" class="fine">The retrospective review appears after the cash session closes, or when you next open this workspace.</div>
  </div>
  <div class="panel" style="margin-bottom:13px">
    <form id="watchlist-search-form" class="watchlist-search-form">
      <div><label for="watchlist-search-input">Add an NSE stock</label><input id="watchlist-search-input" type="search" minlength="2" maxlength="40" autocomplete="off" placeholder="Search symbol or company name, e.g. DOMS" required></div>
      <button type="submit">Search NSE stocks</button>
    </form>
    <div id="watchlist-search-results" class="watchlist-search-results"></div>
  </div>
  <div class="watchlist-layout">
    <div class="panel watchlist-list-panel">
      <div class="panel-head"><div><h3>Saved stocks</h3><div class="desc">Select a symbol to view its chart.</div></div></div>
      <div id="watchlist-items" class="watchlist-items"><div class="watchlist-empty">Loading saved stocks…</div></div>
    </div>
    <div class="panel watchlist-chart-panel">
      <div class="panel-head"><div><h3 id="watchlist-chart-title">Select a stock</h3><div class="desc">NSE Bhavcopy daily candles only</div></div>
        <div class="watchlist-chart-controls">
          <select id="watchlist-timeframe" aria-label="Watchlist chart timeframe">
            <option value="1D">1D · NSE Daily</option>
          </select>
          <button type="button" id="watchlist-chart-refresh" aria-label="Refresh watchlist chart" title="Refresh chart">↻</button>
        </div>
      </div>
      <div id="watchlist-chart" class="watchlist-chart"><div class="watchlist-empty">Choose a saved stock to display its candlestick chart.</div></div>
      <div id="watchlist-chart-note" class="fine">NSE Bhavcopy daily OHLCV only. Intraday broker candles are disabled in NSE-only mode; daily prices are not automatically adjusted for corporate actions.</div>
    </div>
  </div>
</section>
<section class="section" id="system-control">
  <div class="head">
    <div><div class="eyebrow">09 / SYSTEM OPERATIONS</div><h2>Command Center</h2>
      <p>One place to inspect the hosted app, NSE provider connectivity, research endpoints, watchlist storage and recent GitHub Actions runs.</p>
    </div>
    <div><span class="pill" id="sc-run-count">Loading workflow history</span> <button type="button" id="sc-refresh">Refresh system status</button></div>
  </div>
  <div class="notice">Operational visibility only. This workspace does not start, stop or modify research pipelines. A healthy web app does not imply that a model is production-approved or that a trade is eligible.</div>
  <div class="sc-grid">
    <div class="panel sc-status unknown" id="sc-app"><strong>Checking web application</strong><span>Waiting for health response</span></div>
    <div class="panel sc-status unknown" id="sc-market"><strong>Checking NSE providers</strong><span>Checking CM Market and Bhavcopy connectivity</span></div>
    <div class="panel sc-status unknown" id="sc-research"><strong>Checking research feed</strong><span>Checking current discovery snapshot</span></div>
    <div class="panel sc-status unknown" id="sc-trade"><strong>Checking Trade Filter</strong><span>Checking fail-closed eligibility status</span></div>
    <div class="panel sc-status unknown" id="sc-watchlist"><strong>Checking Watchlist storage</strong><span>Checking database connection</span></div>
  </div>
  <div class="panel" style="margin-top:14px">
    <div class="panel-head"><div><h3>Recent GitHub Actions</h3><div class="desc">Latest repository workflow runs, including scheduled research and data-refresh jobs.</div></div><a href="https://github.com/VenkataPrashanth1507/Project-Athena/actions" target="_blank" rel="noopener noreferrer">Open all workflows ↗</a></div>
    <div class="tablewrap"><table><thead><tr><th>Workflow</th><th>Trigger</th><th>Result</th><th>Created</th><th>Details</th></tr></thead><tbody id="sc-runs"><tr><td colspan="5">Loading recent GitHub Actions runs…</td></tr></tbody></table></div>
    <div class="fine" id="sc-checked">System checks have not run yet.</div>
  </div>
</section>
<footer>Project Athena · Built <span id="built"></span> · Official NSE Full Bhavcopy · Live market quotes are separately sourced and must show feed freshness · Historical research only, not financial advice.</footer>
</main></div>
<dialog id="securityModal" class="detail-dialog" aria-labelledby="securityTitle"><div class="dialog-head"><div><div class="eyebrow" id="securitySubtitle">RADAR DETAIL</div><h3 id="securityTitle">Security details</h3></div><button type="button" id="closeSecurityModal">Close ✕</button></div><div id="securityDetails" class="detail-grid"></div><p class="dialog-note">Research snapshot only. Radar score is a heuristic; liquidity bands are historical turnover estimates and do not establish executable liquidity. Price returns use unadjusted bhavcopy closes.</p></dialog><script id="payload" type="application/json">__DATA__</script><script src="dashboard_app.js" defer></script><script src="trade_filter.js" defer></script><script src="theme.js" defer></script><script src="consensus_rankings.js" defer></script><script src="model_performance.js" defer></script><script src="watchlist.js" defer></script><script src="system_control.js" defer></script></body></html>'''

APP_JS = r"""var D=JSON.parse(document.getElementById("payload").textContent),S=D.summary;
function f(v,d){if(v===null||v===undefined||!isFinite(v))return "—";return Number(v).toLocaleString("en-IN",{maximumFractionDigits:d===undefined?2:d})}
function money(v){return v===null?"—":"₹"+f(v)+" Cr"}
function pc(v){return v===null?"—":(v>0?"+":"")+f(v)+"%"}
function cls(v){return v>0?"pos":v<0?"neg":""}
function h(s){return String(s===null||s===undefined?"":s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
document.getElementById("datetag").textContent="Latest session · "+S.latest;
document.getElementById("daterange").textContent=S.first+" to "+S.latest+" · "+f(S.sessions,0)+" verified sessions";
document.getElementById("radardate").textContent=S.latest;

document.getElementById("built").textContent=S.buildUtc;

var LIVE_ENDPOINT=(document.querySelector('meta[name="athena-live-endpoint"]')||{}).content||"/api/live/free-research?limit=15";
var LIVE_REFRESH_MS=45000;
var liveLastSuccess=null;
function liveState(label,state){
 var el=document.getElementById("liveState");
 el.className="live-status"+(state?" "+state:"");
 document.getElementById("liveStateText").textContent=label;
}
function liveTime(value){
 if(!value)return "—";
 var d=new Date(value);
 return Number.isNaN(d.getTime())?"—":d.toLocaleTimeString("en-IN",{timeZone:"Asia/Kolkata"});
}
function renderLive(payload){
 var rows=Array.isArray(payload.rows)?payload.rows:[];
 var status=String(payload.status||"data_unavailable").toLowerCase();
 var connected=status==="connected"&&Number(payload.quotesReceived||0)>0;
 var noCandidates=status==="no_candidates";
 var source=payload.source||"NSE CM Market MCP";
 var capturedAt=payload.capturedAt||payload.receivedAt||null;
 var targetSession=payload.targetSession||"—";
 var discoveryAsOf=payload.discoveryAsOf||"—";
 var quoteCount=Number(payload.quotesReceived||0);
 if(connected)liveLastSuccess=Date.now();
 if(connected)liveState("NSE SNAPSHOT CONNECTED","connected");
 else if(noCandidates)liveState("NO RESEARCH DISCOVERIES","");
 else liveState("NSE QUOTE DATA UNAVAILABLE", "stale");
 var limitations=Array.isArray(payload.limitations)?payload.limitations.join(" "):"";
 var message=source+" · "+String(payload.expectedDelay||"Delayed informational snapshot")+
  ". Target session: "+targetSession+". Research data cutoff: "+discoveryAsOf+
  ". Snapshot received: "+(capturedAt||"not supplied")+
  ". Quotes are display-only and never feed back into model scoring. No order-book depth or execution approval is provided. "+
  String(payload.error||payload.unavailableReason||"")+" "+limitations;
 document.getElementById("liveNotice").textContent=message;
 document.getElementById("liveChecked").textContent="Checked "+liveTime(capturedAt);
 document.getElementById("liveKpis").innerHTML=[
  card("Small/Mid EQ candidates",f(payload.candidateCount||0,0),"Validated native focus list"),
  card("NSE quotes received",f(quoteCount,0),f(payload.candidateCount?100*quoteCount/payload.candidateCount:0,1)+"% quote coverage"),
  card("Target session",targetSession,"Official NSE calendar"),
  card("Research data cutoff",discoveryAsOf,"Latest validated focus session"),
  card("Refresh cycle","45 sec","NSE CM Market informational cache")
 ].join("");
 if(!rows.length){
  document.getElementById("liveTable").innerHTML='<div class="fine">'+h(noCandidates?"No research discoveries passed the current NSE focus gates.":payload.error||"No current NSE quote rows were returned. No fallback prices are used.")+'</div>';
  return;
 }
 var html="<div class='tablewrap'><table><thead><tr><th>Rank</th><th>Symbol</th><th>Market cap</th><th>Research score</th><th>LTP</th><th>Day %</th><th>Volume</th><th>NSE quote time</th><th>Entry status</th><th>Paper trade</th></tr></thead><tbody>";
 rows.forEach(function(row){
  var change=row.changePct===null||row.changePct===undefined?"—":pc(row.changePct);
  var quoteTime=liveTime(row.sourceTimestamp||row.receivedAt);
  html+="<tr><td>"+f(row.rank,0)+"</td>"+
   "<td><span class='symbol'>"+h(row.symbol)+"</span></td>"+
   "<td>"+h(row.marketCapClass||"—")+"</td>"+
   "<td>"+f(row.consensusScore)+"</td>"+
   "<td>"+(row.quoteAvailable?f(row.ltp):"—")+"</td>"+
   "<td class='"+(row.changePct===null||row.changePct===undefined?"":cls(row.changePct))+"'>"+change+"</td>"+
   "<td>"+(row.quoteAvailable?f(row.volume,0):"—")+"</td>"+
   "<td>"+quoteTime+"</td>"+
   "<td>"+h(row.entryStatus||"research_only")+"</td>"+
   "<td>"+(row.paperTradeEligible?"Eligible":"Not approved")+"</td></tr>";
 });
 document.getElementById("liveTable").innerHTML=html+"</tbody></table></div>";
}
async function refreshLive(){
 document.getElementById("liveChecked").textContent="Checking "+new Date().toLocaleTimeString("en-IN",{timeZone:"Asia/Kolkata"});
 if(location.protocol==="file:"){
  liveState("HOSTED NSE ENDPOINT REQUIRED","");
  document.getElementById("liveNotice").textContent="This downloaded HTML artifact runs locally. NSE quote snapshots are available through the hosted dashboard; no private broker token is required.";
  return;
 }
 try{
  var response=await fetch(LIVE_ENDPOINT,{cache:"no-store",headers:{"Accept":"application/json"}});
  var payload=await response.json();
  if(!payload||!Array.isArray(payload.rows)||!payload.status)throw new Error("NSE research snapshot schema is invalid");
  renderLive(payload);
 }catch(error){
  liveState(liveLastSuccess?"NSE CONNECTION FAILED · SNAPSHOT EXPIRED":"NSE FEED NOT CONNECTED","stale");
  document.getElementById("liveNotice").textContent="NSE refresh failed: "+String(error.message||error)+". No cached or fallback quote is used.";
  document.getElementById("liveTable").innerHTML='<div class="fine">Current NSE quote refresh failed. Previous rows are hidden until a new verified snapshot is received.</div>';
 }
}
document.getElementById("refreshLive").addEventListener("click",refreshLive);
refreshLive();
window.setInterval(refreshLive,LIVE_REFRESH_MS);


function renderAssistantSuggestions(){
 var data=D.assistantSuggestions||{status:"not_available",candidates:[]};
 var split=Array.isArray(data.researchCandidates);
 var paperRows=Array.isArray(data.candidates)?data.candidates:[];
 var researchRows=split?data.researchCandidates:paperRows;
 var status=data.status||"not_available";
 var statusLabel=status==="available"?(researchRows.length+" discoveries · "+paperRows.length+" paper candidates"):
  status==="empty"?"No research discoveries":status==="data_blocked"?"Discovery data unavailable":
  status==="invalid"?"Invalid forecast":"Awaiting 08:00 forecast";
 document.getElementById("assistantSuggestionStatus").textContent=statusLabel;
 document.getElementById("assistantSuggestionSummary").textContent=
  (data.forecastDate?"Forecast date "+data.forecastDate+". ":"")+
  (data.targetSession?"Target session "+data.targetSession+". ":"")+
  (data.discoveryAsOf?"Discovery data as of "+data.discoveryAsOf+". ":"")+
  (data.batchId?"Batch "+data.batchId+". ":"")+
  (data.dataCutoff?"Information cutoff "+data.dataCutoff+". ":"")+
  (data.message||"No assistant forecast has been published.");
 var html="";
 function renderCards(rows, mode){
  return rows.map(function(r,i){
   var probs=[];
   if(r.probTop10Pct!==null&&r.probTop10Pct!==undefined)probs.push("Top-10 "+pc(r.probTop10Pct));
   if(r.probTop20Pct!==null&&r.probTop20Pct!==undefined)probs.push("Top-20 "+pc(r.probTop20Pct));
   var upside=r.predictedReturnPct===null||r.predictedReturnPct===undefined?"Not estimated":pc(r.predictedReturnPct);
   var close=r.predictedClosePrice===null||r.predictedClosePrice===undefined?"—":"₹"+f(r.predictedClosePrice);
   var reasons=(Array.isArray(r.rationale)?r.rationale:[String(r.rationale||"")]).filter(Boolean).map(h).join(" ");
   var risks=(Array.isArray(r.riskFlags)?r.riskFlags:[String(r.riskFlags||"")]).filter(Boolean);
   var score=r.consensusScore!==null&&r.consensusScore!==undefined?r.consensusScore:r.radarScore;
   var scoreLabel=mode==="research"?"DISCOVERY RANK ":"PAPER CANDIDATE ";
   var badges='<span class="suggestion-chip">Upside '+upside+'</span><span class="suggestion-chip">Forecast close '+close+'</span>'+
    (probs.length?'<span class="suggestion-chip">'+probs.map(h).join(" · ")+'</span>':'<span class="suggestion-chip">Top-gainer probability not calibrated</span>');
   if(mode==="research"){
    badges='<span class="suggestion-chip">Cross-engine support '+h(r.rankerSupport||"—")+'/3</span>'+
     '<span class="suggestion-chip">Evidence families '+h(r.evidenceFamilyCount||"—")+'</span>'+
     '<span class="suggestion-chip">'+h(r.candidateTier||"Research priority")+'</span>';
   }
   return '<article class="suggestion-card"><div class="suggestion-top"><div><div class="eyebrow">'+scoreLabel+(r.rank||i+1)+' · '+h(r.marketCapClass)+'</div><h3>'+h(r.symbol)+' <span class="series">'+h(r.series||"NSE")+'</span></h3></div><span class="score">'+(score!==null&&score!==undefined?f(score,1):"—")+'</span></div>'+
    '<div class="suggestion-meta">'+badges+'</div>'+
    '<p>'+reasons+'</p>'+(r.catalyst?'<p><strong>Catalyst:</strong> '+h(r.catalyst)+'</p>':'')+
    '<div class="stat"><span>Tradeability</span><strong>'+h(r.tradeabilityStatus||r.tradeability||(mode==="research"?"Research only · not execution-approved":"Review required"))+'</strong></div>'+
    (r.entryConditions?'<div class="stat"><span>Entry condition</span><strong>'+h(r.entryConditions)+'</strong></div>':'')+
    (r.invalidation?'<div class="stat"><span>Invalidation</span><strong>'+h(r.invalidation)+'</strong></div>':'')+
    '<div class="suggestion-risk">'+(risks.length?"Risk flags: "+risks.map(h).join(" · "):"No additional risk flags supplied; market risk remains.")+'</div></article>';
  }).join("");
 }
 if(researchRows.length){
  html+='<div class="eyebrow">RESEARCH DISCOVERIES · '+researchRows.length+' · NOT PAPER-TRADE APPROVALS</div>'+renderCards(researchRows,"research");
 }else if(data.discoveryStatus==="no_discoveries"){
  html+='<div class="fine">The discovery engines completed with valid inputs and found no qualifying research candidates for this session.</div>';
 }else{
  html+='<div class="fine">The research discovery list is unavailable or could not be verified. This is a data-readiness status, not evidence that the market had zero opportunities.</div>';
 }
 if(split){
  html+='<div class="eyebrow" style="margin-top:18px">PAPER-TRADE ADMISSIONS · '+paperRows.length+'</div>';
  if(paperRows.length){
   html+=renderCards(paperRows,"paper");
  }else{
   html+='<div class="fine">No candidates passed the separate paper-trade admission gate. Research discoveries above remain visible and have not been deleted.</div>';
  }
 }
 document.getElementById("assistantSuggestionList").innerHTML=html;
}

renderAssistantSuggestions();
function renderSuggestions(){
 var rows=Array.isArray(D.suggestions)?D.suggestions:[];
 var marketCap=D.marketCap||D.analysis.marketCap||{};
 document.getElementById("suggestionDate").textContent="Research as of "+S.latest;
 document.getElementById("suggestionKpis").innerHTML=[
  card("Eligible candidates",f(rows.length,0),"AMFI Small-/Mid-cap screen"),
  card("Tier 1 exceptional",f(rows.filter(function(r){return r.candidateTier==="Tier 1 · Exceptional"}).length,0),"Higher evidence + stronger turnover"),
  card("Tier 2 speculative",f(rows.filter(function(r){return r.candidateTier==="Tier 2 · Speculative"}).length,0),"Bounded-risk paper candidates"),
  card("AMFI map",marketCap.status==="available"?"Loaded":"Unavailable",marketCap.asOf||"Classification source")
 ].join("");
 if(marketCap.status!=="available"){
  document.getElementById("suggestionNotice").textContent="Suggestions withheld: the official AMFI market-cap classification could not be loaded. Athena will not include Large-cap or unclassified stocks as a workaround.";
 }else{
  document.getElementById("suggestionNotice").textContent="Latest verified end-of-day screen. AMFI classification as of "+marketCap.asOf+". Large-cap and unclassified securities are excluded. These are research candidates, not calibrated probabilities or buy/sell instructions.";
 }
 if(!rows.length){
  document.getElementById("suggestionList").innerHTML='<div class="fine">No Small-/Mid-cap securities currently meet the evidence rules. No candidates will be forced into the list.</div>';
 }else{
  document.getElementById("suggestionList").innerHTML=rows.map(function(r,i){
   var signals=(r.signalTypes||[]).map(h).join(" · ");
   var reasons=(r.rationale||[]).map(h).join(" ");
   var risks=(r.riskFlags||[]);
   return '<article class="suggestion-card"><div class="suggestion-top"><div><div class="eyebrow">RANK '+(i+1)+' · '+h(r.marketCapClass)+' · '+h(r.candidateTier||"Radar")+'</div><h3>'+h(r.symbol)+' <span class="series">'+h(r.series)+'</span></h3></div><span class="score">'+f(r.score,0)+'/100</span></div>'+
    '<div class="suggestion-meta"><span class="suggestion-chip">'+signals+'</span><span class="suggestion-chip">1D '+pc(r.ret1)+'</span><span class="suggestion-chip">5D '+pc(r.ret5)+'</span><span class="suggestion-chip">Rel vol '+(r.relVol===null?"—":f(r.relVol)+"×")+'</span></div>'+
    '<p>'+reasons+'</p><div class="stat"><span>Paper-trade status</span><strong>'+h(r.tradeabilityStatus||"Research only")+'</strong></div>'+
    '<div class="stat"><span>Turnover baseline</span><strong>₹'+f(r.medianTurnover)+' Cr</strong></div>'+
    '<div class="stat"><span>Liquidity</span><strong class="warn">'+h(r.liquidity)+'</strong></div>'+
    '<div class="suggestion-risk">'+(risks.length?"Risk flags: "+risks.map(h).join(" · "):"No additional automated risk flag; normal market risk remains.")+'</div>'+
    '<div class="suggestion-risk">Controls: '+(r.requiredControls||[]).map(h).join(" · ")+'</div></article>';
  }).join("");
 }
 document.getElementById("suggestionMethod").textContent="Method: high-recall union of independent positive momentum, 20-session breakout, early relative-volume ignition and turnover-ignition signals. Tier 1/2 are conditional paper candidates only; confirm price bands, surveillance, live spread/depth, gap risk and stop feasibility. Radar score is a heuristic, not a probability or expected return. No intraday feed is used.";
}
renderSuggestions();
function card(a,b,c,k){return '<div class="card"><div class="label">'+a+'</div><div class="value '+(k||'')+'">'+b+'</div><div class="hint">'+c+'</div></div>'}
document.getElementById("kpis").innerHTML=[
card("Securities scanned",f(S.latestSymbols,0),"All series · equity Radar "+f(S.latestEquitySymbols,0)),
card("Breadth",f(S.adv,0)+" / "+f(S.dec,0),"Advancers / decliners",S.adv>=S.dec?"pos":"neg"),
card("Median daily move",pc(S.median),"Equity series only",cls(S.median)),
card("Reported turnover",money(S.turnover),"Aggregate latest-session turnover"),
card("Extreme movers",f(S.g5,0)+" / "+f(S.l5,0),"Above +5% / below −5%")
].join("");
function chart(id,arr,keys,colors,formatter){var c=document.getElementById(id),ctx=c.getContext("2d"),w=c.clientWidth,ht=c.clientHeight,dp=window.devicePixelRatio||1;c.width=w*dp;c.height=ht*dp;ctx.scale(dp,dp);ctx.clearRect(0,0,w,ht);var vals=[];arr.forEach(function(x){keys.forEach(function(k){vals.push(Number(x[k]||0))})});var mn=Math.min(0,...vals),mx=Math.max(1,...vals),L=42,R=8,T=10,B=24,pw=w-L-R,ph=ht-T-B;ctx.font="10px system-ui";ctx.textAlign="right";for(var i=0;i<=4;i++){var y=T+ph*i/4;ctx.strokeStyle="#263a47";ctx.beginPath();ctx.moveTo(L,y);ctx.lineTo(w-R,y);ctx.stroke();ctx.fillStyle="#8ca2b0";ctx.fillText(formatter(mx-(mx-mn)*i/4),L-5,y+3)}keys.forEach(function(k,z){ctx.beginPath();ctx.strokeStyle=colors[z];ctx.lineWidth=1.8;arr.forEach(function(x,i){var px=L+pw*i/Math.max(1,arr.length-1),py=T+ph*(mx-Number(x[k]||0))/(mx-mn);if(i===0)ctx.moveTo(px,py);else ctx.lineTo(px,py)});ctx.stroke()});ctx.textAlign="center";ctx.fillStyle="#8196a4";[0,.25,.5,.75,1].forEach(function(p){var i=Math.round((arr.length-1)*p);if(arr[i])ctx.fillText(arr[i].date.slice(5),L+pw*p,ht-5)})}
var last=D.daily.slice(-100);
chart("breadth",last,["adv","dec"],["#61c99d","#ec8084"],function(v){return f(v,0)});
chart("turnover",last,["turnover"],["#62d8d0"],function(v){return f(v,0)});
function bars(id,obj){var e=Object.entries(obj||{}).sort(function(a,b){return b[1]-a[1]}),mx=Math.max(1,...e.map(function(x){return x[1]}));document.getElementById(id).innerHTML=e.map(function(x){return '<div class="barrow"><span>'+h(x[0])+'</span><div class="barbg"><div class="barfill" style="width:'+100*x[1]/mx+'%"></div></div><strong>'+f(x[1],0)+'</strong></div>'}).join("")}
bars("seriesbars",S.seriesLatest);bars("allseries",S.seriesAll);bars("liqbars",D.liquidity);bars("assetbars",S.assetClassSymbolCounts);bars("unknownbars",S.unknownSeries);
document.getElementById("extremes").innerHTML=[["Above +5%",S.g5],["Below −5%",S.l5],["SM/ST/SZ SME equity rows · history",S.smeEquityRows],["Non-equity / unclassified latest securities",S.nonEquityLatestSymbols],["Separate SME daily files",S.separateSmeFiles]].map(function(x){return '<div class="stat"><span>'+x[0]+'</span><strong>'+f(x[1],0)+'</strong></div>'}).join("");
function table(rows,mode,limit){var cols=mode==="radar"?["Symbol","Score","1D","5D","20D","Rel vol","Rel turn","Delivery","20D break","Liquidity","Evidence","Discovery"]:mode==="activity"?["Symbol","Rel vol","Qty","1D","Turnover","Liquidity"]:["Symbol","1D","5D","20D","Turnover","Liquidity"];var html="<div class='tablewrap'><table><thead><tr>"+cols.map(function(x){return "<th>"+x+"</th>"}).join("")+"</tr></thead><tbody>";rows.slice(0,limit||100).forEach(function(r){var sym='<span class="symbol">'+h(r.symbol)+'</span><span class="series">'+h(r.series)+'</span>',t="<tr><td>"+sym+"</td>";if(mode==="radar"){t+='<td><span class="score">'+f(r.score,0)+'</span></td><td class="'+cls(r.ret1)+'">'+pc(r.ret1)+'</td><td class="'+cls(r.ret5)+'">'+pc(r.ret5)+'</td><td class="'+cls(r.ret20)+'">'+pc(r.ret20)+'</td><td>'+(r.relVol===null?"—":f(r.relVol)+"×")+'</td><td>'+(r.relTurn===null?"—":f(r.relTurn)+"×")+'</td><td>'+(r.delivery===null?"—":f(r.delivery)+"%")+'</td><td>'+(r.breakout?"Yes":"—")+'</td><td class="warn">'+h(r.liquidity)+'</td><td>'+h(r.evidence)+'</td><td>'+h(r.discovery)+'</td>'}else if(mode==="activity"){t+='<td class="warn">'+(r.relVol===null?"—":f(r.relVol)+"×")+'</td><td>'+f(r.volume,0)+'</td><td class="'+cls(r.ret1)+'">'+pc(r.ret1)+'</td><td>'+money(r.turnover)+'</td><td class="warn">'+h(r.liquidity)+'</td>'}else{t+='<td class="'+cls(r.ret1)+'">'+pc(r.ret1)+'</td><td class="'+cls(r.ret5)+'">'+pc(r.ret5)+'</td><td class="'+cls(r.ret20)+'">'+pc(r.ret20)+'</td><td>'+money(r.turnover)+'</td><td class="warn">'+h(r.liquidity)+'</td>'}html+=t+"</tr>"});return html+"</tbody></table></div>"}

function researchTable(rows){
 if(!rows||!rows.length)return '<div class="fine">No securities met these rules in the latest session. This is a valid result, not a data error.</div>';
 var html="<div class='tablewrap'><table><thead><tr><th>Symbol</th><th>Score</th><th>1D</th><th>5D</th><th>20D</th><th>Rel vol</th><th>Turnover</th><th>Liquidity</th></tr></thead><tbody>";
 rows.forEach(function(r){
  html+='<tr><td><span class="symbol">'+h(r.symbol)+'</span><span class="series">'+h(r.series)+'</span></td>'+
   '<td><span class="score">'+f(r.score,0)+'</span></td>'+
   '<td class="'+cls(r.ret1)+'">'+pc(r.ret1)+'</td>'+
   '<td class="'+cls(r.ret5)+'">'+pc(r.ret5)+'</td>'+
   '<td class="'+cls(r.ret20)+'">'+pc(r.ret20)+'</td>'+
   '<td>'+(r.relVol===null?"—":f(r.relVol)+"×")+'</td>'+
   '<td>'+money(r.turnover)+'</td><td class="warn">'+h(r.liquidity)+'</td></tr>';
 });
 return html+"</tbody></table></div>";
}
var A=D.analysis;
document.getElementById("analysisDate").textContent="As of "+A.asOf;
document.getElementById("analysisRegime").innerHTML="<strong>"+h(A.regime)+"</strong> — "+h(A.rationale);
document.getElementById("analysisKpis").innerHTML=[
 card("Advancers / decliners",f(A.breadth.advancers,0)+" / "+f(A.breadth.decliners,0),"Latest valid daily returns",A.breadth.advancers>=A.breadth.decliners?"pos":"neg"),
 card("5-session participation",f(A.breadth.positive5dPct)+"%","Securities with positive 5D return"),
 card("Volume expansion",f(A.activity.volumeExpanding,0),"At least 1.5× own 20-session median"),
 card("Confirmed breakouts",f(A.activity.volumeConfirmedBreakouts,0),"20-session high + activity + liquidity")
].join("");
document.getElementById("analysisObservations").innerHTML=A.observations.map(function(x){return '<div class="stat"><span>'+h(x)+'</span></div>'}).join("");
document.getElementById("analysisRisk").innerHTML=[
 ["Positive 20-session returns",f(A.breadth.positive20dPct)+"%"],
 ["Thin / very thin liquidity",f(A.risk.thinLiquidityPct)+"% · "+f(A.risk.thinLiquidityCount,0)+" securities"],
 ["Daily return dispersion · IQR",pc(A.breadth.dailyIqrPct)],
 ["Securities with liquidity history",f(A.risk.rowsWithLiquidityHistory,0)+" / "+f(A.risk.activeEquities,0)]
].map(function(x){return '<div class="stat"><span>'+h(x[0])+'</span><strong>'+h(x[1])+'</strong></div>'}).join("");
document.getElementById("analysisMomentum").innerHTML=researchTable(A.momentumWatch);
document.getElementById("analysisBreakouts").innerHTML=researchTable(A.breakoutWatch);

document.getElementById("gainers").innerHTML=table(D.gainers,"gainers",15);
var radarPage=0;
function renderRadar(resetPage){
 if(resetPage===true)radarPage=0;
 var q=document.getElementById("search").value.toUpperCase().trim(),
     s=document.getElementById("rs").value,l=document.getElementById("liq").value,
     discovery=document.getElementById("discovery").value,
     minScore=Number(document.getElementById("minscore").value||0),
     minVol=Number(document.getElementById("minvol").value||0),
     sortKey=document.getElementById("sortBy").value,
     sortOrder=document.getElementById("sortOrder").value,
     source=document.getElementById("rset").value==="gainers"?D.gainers:D.radar;
 var rows=source.filter(function(r){
  return (!q||r.symbol.indexOf(q)>=0)
   &&(s==="all"||(s==="other"?["EQ","BE","BZ","SM","ST","SZ"].indexOf(r.series)<0:r.series===s))
   &&(l==="all"||r.liquidity===l)
   &&(discovery==="all"||r.discovery===discovery)
   &&(r.score!==null&&r.score>=minScore)
   &&(minVol===0||(r.relVol!==null&&r.relVol>=minVol));
 });
 rows.sort(function(a,b){
  var av=a[sortKey],bv=b[sortKey],cmp=0;
  if(av===null||av===undefined)return bv===null||bv===undefined?0:1;
  if(bv===null||bv===undefined)return -1;
  if(typeof av==="string"||typeof bv==="string")cmp=String(av).localeCompare(String(bv));
  else cmp=Number(av)-Number(bv);
  if(cmp===0)cmp=a.symbol.localeCompare(b.symbol);
  return sortOrder==="asc"?cmp:-cmp;
 });
 window.athenaFilteredRadar=rows;
 var requested=document.getElementById("pageSize").value,
     pageSize=requested==="all"?Math.max(1,rows.length):Number(requested),
     pages=Math.max(1,Math.ceil(rows.length/pageSize));
 radarPage=Math.max(0,Math.min(radarPage,pages-1));
 var start=radarPage*pageSize,visible=rows.slice(start,start+pageSize),
     first=rows.length?start+1:0,lastRow=Math.min(start+pageSize,rows.length);
 document.getElementById("radarCount").textContent=rows.length+" matches · showing "+first+"–"+lastRow;
 document.getElementById("radartable").innerHTML=table(visible,"radar",visible.length);
 document.getElementById("pager").innerHTML='<button type="button" id="prevPage" '+(radarPage===0?"disabled":"")+'>← Previous</button><span>Page '+(radarPage+1)+' of '+pages+'</span><button type="button" id="nextPage" '+(radarPage>=pages-1?"disabled":"")+'>Next →</button>';
}
["search","rs","liq","discovery","minscore","minvol","rset","sortBy","sortOrder","pageSize"].forEach(function(id){
 var el=document.getElementById(id);
 el.addEventListener(id==="search"?"input":"change",function(){renderRadar(true)});
});
document.getElementById("resetFilters").addEventListener("click",function(){
 ["rs","liq","discovery","minscore","minvol","rset","sortBy","sortOrder","pageSize"].forEach(function(id){
  var el=document.getElementById(id);
  el.value=({rs:"all",liq:"all",discovery:"all",minscore:"0",minvol:"0",rset:"radar",sortBy:"score",sortOrder:"desc",pageSize:"100"})[id];
 });
 document.getElementById("search").value="";
 renderRadar(true);
});
document.getElementById("pager").addEventListener("click",function(event){
 var button=event.target.closest("button");
 if(!button||button.disabled)return;
 if(button.id==="prevPage")radarPage--;
 if(button.id==="nextPage")radarPage++;
 renderRadar(false);
});
document.getElementById("csvExport").addEventListener("click",function(){
 var rows=window.athenaFilteredRadar||[];
 var keys=["symbol","series","assetClass","close","score","ret1","ret5","ret20","relVol","relTurn","delivery","deliveryPremium","breakout","liquidity","medianTurnover","evidence","discovery"];
 var quote=function(v){return '"'+String(v===null||v===undefined?"":v).replace(/"/g,'""')+'"';};
 var csv=[keys.join(","),...rows.map(function(r){return keys.map(function(k){return quote(r[k])}).join(",")})].join("\r\n");
 var blob=new Blob(["\uFEFF",csv],{type:"text/csv;charset=utf-8"});
 var url=URL.createObjectURL(blob),a=document.createElement("a");
 a.href=url;a.download="athena_radar_"+S.latest+"_filtered.csv";
 document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);
});
document.getElementById("jsonExport").addEventListener("click",function(){
 var rows=window.athenaFilteredRadar||[];
 var exportData={metadata:{project:"Project Athena",session:S.latest,builtUtc:S.buildUtc,recordCount:rows.length,description:"Filtered Radar results; scores are research heuristics, not probabilities."},records:rows};
 var blob=new Blob([JSON.stringify(exportData,null,2)],{type:"application/json;charset=utf-8"});
 var url=URL.createObjectURL(blob),a=document.createElement("a");
 a.href=url;a.download="athena_radar_"+S.latest+"_filtered.json";
 document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);
});
document.getElementById("radartable").addEventListener("click",function(event){
 var row=event.target.closest("tbody tr");
 if(!row)return;
 var symbol=row.querySelector(".symbol")?.textContent||"",
     series=row.querySelector(".series")?.textContent||"",
     item=(window.athenaFilteredRadar||[]).find(function(r){return r.symbol===symbol&&r.series===series});
 if(!item)return;
 document.getElementById("securityTitle").textContent=item.symbol+" · "+item.series;
 document.getElementById("securitySubtitle").textContent=item.group+" · "+item.assetClass;
 var fields=[
  ["Radar score",f(item.score,1)+"/100"],["Evidence strength",item.evidence],["Discovery priority",item.discovery],
  ["Last close",item.close===null?"—":"₹"+f(item.close)],["1-session return",pc(item.ret1)],["5-session return",pc(item.ret5)],
  ["20-session return",pc(item.ret20)],["60-session return",pc(item.ret60)],["120-session return",pc(item.ret120)],["Relative volume",item.relVol===null?"—":f(item.relVol)+"×"],
  ["Relative turnover",item.relTurn===null?"—":f(item.relTurn)+"×"],["Reported turnover",money(item.turnover)],
  ["Traded quantity",f(item.volume,0)],["Delivery percentage",item.delivery===null?"—":f(item.delivery)+"%"],
  ["Delivery vs prior median",item.deliveryPremium===null?"—":f(item.deliveryPremium)+"×"],
  ["Liquidity band",item.liquidity],["20-session breakout",item.breakout?"Above prior 20-session high":"Not detected"]
 ];
 document.getElementById("securityDetails").innerHTML=fields.map(function(x){return '<div class="detail-item"><span>'+h(x[0])+'</span><strong>'+h(x[1])+'</strong></div>'}).join("");
 document.getElementById("securityModal").showModal();
});
document.getElementById("closeSecurityModal").addEventListener("click",function(){
 document.getElementById("securityModal").close();
});
renderRadar();
document.getElementById("voltable").innerHTML=table(D.volume,"activity",40);
document.getElementById("turntable").innerHTML=table(D.turnoverLeaders,"activity",40);
document.getElementById("btcards").innerHTML=D.backtest.map(function(b){return '<div class="bt"><h4>Forward '+b.horizon+'-session return</h4><div class="hint">Top 5% Radar selections</div><div class="big '+cls(b.radar.mean)+'">'+pc(b.radar.mean)+'</div><div class="stat"><span>Median</span><strong>'+pc(b.radar.median)+'</strong></div><div class="stat"><span>Win rate</span><strong>'+pc(b.radar.win)+'</strong></div><div class="stat"><span>Top 1% outcome rate</span><strong>'+pc(b.radar.top1)+'</strong></div><div class="stat"><span>Universe mean</span><strong>'+pc(b.universe.mean)+'</strong></div><div class="stat"><span>Down ≤ −5%</span><strong class="neg">'+pc(b.radar.down5)+'</strong></div><div class="stat"><span>Sessions tested</span><strong>'+f(b.sessions,0)+'</strong></div></div>'}).join("");
document.getElementById("bttable").innerHTML="<div class='tablewrap'><table><thead><tr><th>Horizon</th><th>Radar mean</th><th>Universe mean</th><th>Radar median</th><th>Win rate</th><th>Top 1% rate</th><th>Down ≤ −5%</th></tr></thead><tbody>"+D.backtest.map(function(b){return '<tr><td>'+b.horizon+' sessions</td><td class="'+cls(b.radar.mean)+'">'+pc(b.radar.mean)+'</td><td>'+pc(b.universe.mean)+'</td><td>'+pc(b.radar.median)+'</td><td>'+pc(b.radar.win)+'</td><td>'+pc(b.radar.top1)+'</td><td class="neg">'+pc(b.radar.down5)+'</td></tr>'}).join("")+"</tbody></table></div>";
document.getElementById("qkpis").innerHTML=[card("Verified sessions",f(S.sessions,0)+" / "+f(S.target,0),"Complete archive","pos"),card("Normalized rows",f(S.rows,0),"Security × series × session"),card("Unique symbols",f(S.symbols,0),"Full history"),card("Raw manifest files",f(S.rawManifest,0),"Exchange-date verified"),card("Parquet partitions",f(S.partitions,0),"Monthly datasets")].join("");
document.getElementById("integrity").innerHTML=[["Duplicate security-date keys",S.duplicates],["Invalid/missing close rows",S.badClose],["Exchange-date mismatches",S.dateMismatch],["Separate SME archive files",S.separateSmeFiles],["SM-series rows in Full Bhavcopy",S.smRows]].map(function(x){return '<div class="stat"><span>'+x[0]+'</span><strong>'+f(x[1],0)+'</strong></div>'}).join("");
document.getElementById("notes").innerHTML=S.notes.map(function(n,i){return '<div class="stat"><span>'+f(i+1,0)+". "+h(n)+'</span></div>'}).join("");
var STOCK_INTELLIGENCE_PANES = ["suggestions", "analysis", "radar", "trade-filter", "consensus"];
function selectStockIntelligencePane(id) {
 var tabs=document.getElementById("stock-intelligence-tabs"),
     panes=document.getElementById("stock-intelligence-panes"),
     pane=document.getElementById(id);
 if(!tabs||!panes||!pane||!pane.classList.contains("si-pane"))return false;
 document.querySelectorAll(".section").forEach(function(x){x.classList.toggle("active",x.id==="stock-intelligence")});
 document.querySelectorAll(".nav button[data-tab]").forEach(function(x){x.classList.toggle("active",x.getAttribute("data-tab")==="stock-intelligence")});
 panes.querySelectorAll(".si-pane").forEach(function(x){
  var selected=x===pane;
  x.classList.toggle("active",selected);
  x.setAttribute("aria-hidden",selected?"false":"true");
 });
 tabs.querySelectorAll("[data-si-tab]").forEach(function(x){
  var selected=x.getAttribute("data-si-tab")===id;
  x.classList.toggle("active",selected);
  x.setAttribute("aria-selected",selected?"true":"false");
  x.setAttribute("tabindex",selected?"0":"-1");
 });
 return true;
}
window.athenaSelectIntelligenceTab=selectStockIntelligencePane;
function tab(id){
 if(STOCK_INTELLIGENCE_PANES.indexOf(id)>=0){selectStockIntelligencePane(id);return;}
 document.querySelectorAll(".section").forEach(function(x){x.classList.toggle("active",x.id===id)});
 document.querySelectorAll(".nav button[data-tab]").forEach(function(x){x.classList.toggle("active",x.getAttribute("data-tab")===id)});
 if(id==="stock-intelligence"){
  var current=document.querySelector("#stock-intelligence-panes .si-pane.active");
  selectStockIntelligencePane(current?current.id:"suggestions");
 }
}
document.querySelectorAll(".nav button[data-tab]").forEach(function(x){x.addEventListener("click",function(){tab(x.getAttribute("data-tab"))})});
document.querySelectorAll("#stock-intelligence-tabs [data-si-tab]").forEach(function(x){x.addEventListener("click",function(){selectStockIntelligencePane(x.getAttribute("data-si-tab"))})});
window.addEventListener("resize",function(){chart("breadth",last,["adv","dec"],["#61c99d","#ec8084"],function(v){return f(v,0)});chart("turnover",last,["turnover"],["#62d8d0"],function(v){return f(v,0)})});
// Experimental machine-learning forecast layer. Kept separate from the
// heuristic Discovery Radar and the production paper-trade admission gates.
async function loadResearchPredictions(){
 var statusEl=document.getElementById("researchPredictionStatus");
 var summaryEl=document.getElementById("researchPredictionSummary");
 var kpisEl=document.getElementById("researchPredictionKpis");
 var tableEl=document.getElementById("researchPredictionTable");
 var noteEl=document.getElementById("researchPredictionNote");
 if(!statusEl||!summaryEl||!kpisEl||!tableEl)return;
 function empty(label,message){
  statusEl.textContent=label;
  summaryEl.textContent=message;
  kpisEl.innerHTML="";
  tableEl.innerHTML='<div class="fine">No current experimental prediction rows are published.</div>';
 }
 try{
  var response=await fetch("./research_predictions.json?ts="+Date.now(),{cache:"no-store",headers:{"Accept":"application/json"}});
  if(!response.ok)throw new Error("Research prediction feed returned HTTP "+response.status);
  var data=await response.json();
  if(!data||data.schemaVersion!==1||!data.predictionStatus)throw new Error("Research prediction schema is invalid");
  var validation=data.validation||{};
  var training=data.training||{};
  var universe=data.universe||{};
  var rows=Array.isArray(data.candidates)?data.candidates:[];
  var target=data.targetSession||"No target session";
  var assessment=validation.researchAssessment||validation.status||"not evaluated";
  statusEl.textContent=data.status==="research_predictions_available"?"EXPERIMENTAL · "+rows.length+" candidates":String(data.status||"not available").replaceAll("_"," ").toUpperCase();
  summaryEl.textContent=
   "Model "+String(data.modelVersion||"unknown")+
   " · NSE data as of "+String(data.asOf||"unknown")+
   " · target "+target+
   " · generated "+String(data.generatedAt||"timestamp unavailable")+
   ". "+String(data.message||"No additional model status supplied.")+
   " Validation: "+assessment+". Production release is disabled.";
  var lift=validation.top5LiftPercentagePoints;
  var liftLabel=lift===null||lift===undefined?"Not established":pc(lift);
  var liftHint=lift===null||lift===undefined?"Chronological holdout vs momentum baseline": "Top-5 mean return advantage vs momentum baseline";
  kpisEl.innerHTML=[
   card("Training observations",f(training.rows||0,0),f(training.sessions||0,0)+" matured NSE sessions"),
   card("Current liquid candidates",f(universe.liquidCandidates||0,0),f(universe.currentCandidatesScored||0,0)+" scored Small/Mid EQ names"),
   card("Walk-forward top-5 lift",liftLabel,liftHint,lift!==null&&lift>0?"pos":lift!==null&&lift<0?"neg":""),
   card("Validation sessions",f(validation.validationSessions||0,0),validation.status==="evaluated"?"Final chronological holdout":"Validation incomplete"),
   card("MAE",validation.maePct===null||validation.maePct===undefined?"Not measured":pc(validation.maePct), "Absolute error in next-session intraday return")
  ].join("");
  if(!rows.length){
   var tournament=validation.challengerTournament||{};
   var challengerRows=Array.isArray(tournament.models)?tournament.models:[];
   var emptyHtml='<div class="fine">'+h(data.message||"No candidates were published for this target session.")+'</div>';
   if(challengerRows.length){
    emptyHtml+='<div class="eyebrow" style="margin-top:14px">CHALLENGER TOURNAMENT · LOCKED BASELINE: '+h(tournament.selectionBaseline||"Not available")+'</div>';
    emptyHtml+='<div class="fine">Selection metrics use earlier folds. The final chronological holdout is used only to accept or reject the preselected model.</div>';
    emptyHtml+='<table><thead><tr><th>Challenger</th><th>Selection lift</th><th>Selection rank IC</th><th>Holdout lift</th><th>Holdout rank IC</th><th>Decision</th></tr></thead><tbody>';
    challengerRows.forEach(function(row){
     var decision=row.holdoutPass&&row.selectionPass?"PASS":row.selectionPass?"FAILED HOLDOUT":"NOT SELECTED";
     var selectionLift=row.selectionTop5LiftVsLockedBaselinePp;
     var holdoutLift=row.holdoutTop5LiftVsLockedBaselinePp;
     emptyHtml+='<tr><td><strong>'+h(row.model)+'</strong></td>'+
      '<td>'+((selectionLift===null||selectionLift===undefined)?"—":pc(selectionLift))+'</td>'+
      '<td>'+((row.selectionRankIcSpearman===null||row.selectionRankIcSpearman===undefined)?"—":f(row.selectionRankIcSpearman,3))+'</td>'+
      '<td>'+((holdoutLift===null||holdoutLift===undefined)?"—":pc(holdoutLift))+'</td>'+
      '<td>'+((row.holdoutRankIcSpearman===null||row.holdoutRankIcSpearman===undefined)?"—":f(row.holdoutRankIcSpearman,3))+'</td>'+
      '<td>'+h(decision)+'</td></tr>';
    });
    emptyHtml+='</tbody></table>';
   }
   tableEl.innerHTML=emptyHtml;
  }else{
   var html="<table><thead><tr><th>Rank</th><th>Symbol</th><th>Market cap</th><th>Predicted next-session open→close</th><th>Top-20% return chance</th><th>Discovery rank</th><th>Median turnover</th><th>Holdout P75 absolute error</th><th>Historical range context</th></tr></thead><tbody>";
   rows.forEach(function(row){
    var holdoutError=row.historicalP75AbsoluteErrorPct===null||row.historicalP75AbsoluteErrorPct===undefined?
      "Not measured":pc(row.historicalP75AbsoluteErrorPct);
    var prob=row.probTop20Pct===null||row.probTop20Pct===undefined?"Withheld":pc(row.probTop20Pct);
    var risk=row.riskDistancePct===null||row.riskDistancePct===undefined?"Not available":pc(row.riskDistancePct);
    var turnover=row.medianTurnoverCr===null||row.medianTurnoverCr===undefined?"—":"₹"+f(row.medianTurnoverCr,2)+" Cr";
    html+="<tr><td>"+f(row.rank,0)+"</td>"+
      "<td><strong>"+h(row.symbol)+"</strong></td>"+
      "<td>"+h(row.marketCapClass||"Unverified")+"</td>"+
      "<td class='"+(Number(row.predictedIntradayReturnPct)>=0?"pos":"neg")+"'>"+pc(row.predictedIntradayReturnPct)+"</td>"+
      "<td>"+h(prob)+"</td>"+
      "<td>"+h(row.discoveryRank===null||row.discoveryRank===undefined?"—":row.discoveryRank)+"</td>"+
      "<td>"+h(turnover)+"</td>"+
      "<td>"+h(holdoutError)+"</td>"+
      "<td>"+h(risk)+"</td></tr>";
   });
   html+="</tbody></table>";
   tableEl.innerHTML=html;
  }
  if(noteEl){
   noteEl.textContent=
    "RESEARCH ONLY. Target is next-session open-to-close return, not a guaranteed gain or a pre-open execution price. The next session's opening price is unknown before the market opens. The risk-distance figure is a historical intraday-range context, not a stop-loss. Paper-trade eligibility is false. The Top-20% figure is the estimated chance of ranking in the next-session top quintile of the liquid EQ training universe, and is shown only if chronological validation clears its research thresholds. Holdout P75 error is empirical absolute error, not a confidence interval. The experimental model is trained on broad liquid main-board EQ history; current Small/Mid-cap labels filter today's candidates only and are not reconstructed retrospectively. Model training permissions and production release remain unverified/disabled.";
  }
 }catch(error){
  empty("FEED UNAVAILABLE","The experimental research prediction feed could not be verified: "+String(error&&error.message||error)+". Discovery Radar remains available independently.");
 }
}
loadResearchPredictions();
"""


if __name__ == "__main__":
    main()
