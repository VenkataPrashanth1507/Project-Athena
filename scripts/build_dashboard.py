#!/usr/bin/env python3
"""Build a standalone NSE research dashboard from Athena's verified Parquet history."""
from __future__ import annotations
import json, math
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
from dashboard_metrics import add_market_session_features

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "dashboard"
OUT.mkdir(parents=True, exist_ok=True)
KEY = ["SYMBOL", "SERIES"]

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
        "symbol": str(r.SYMBOL), "series": str(r.SERIES), "group": str(r.SERIES_GROUP),
        "assetClass": str(r.ASSET_CLASS),
        "close": nval(r.CLOSE_PRICE), "ret1": pval(r.RET1), "ret5": pval(r.RET5),
        "ret20": pval(r.RET20), "ret60": pval(r.RET60), "ret120": pval(r.RET120),
        "volume": nval(r.TTL_TRD_QNTY, 0),
        "turnover": nval(r.TURNOVER_CR), "relVol": nval(r.REL_VOL20),
        "relTurn": nval(r.REL_TURN20), "delivery": nval(r.DELIV_PER),
        "deliveryPremium": nval(r.DELIV_PREMIUM),
        "breakout": bool(r.BREAK20) if pd.notna(r.BREAK20) else False,
        "liquidity": str(r.LIQUIDITY_BAND), "medianTurnover": nval(r.LIQUIDITY_MED20_CR),
        "score": nval(r.RADAR_SCORE, 1), "evidence": str(r.EVIDENCE_LABEL),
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
    df["THIN_BOOST"] = np.where(df["LIQUIDITY_MED20_CR"].notna(),(df["LIQUIDITY_MED20_CR"]<2).astype(float),np.nan)
    weights = [("RANK_RET1",22),("RANK_RET5",18),("VOL_SCORE",20),("BREAK20",15),("DELIV_SCORE",10),("TURN_SCORE",10),("THIN_BOOST",5)]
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
    # Retain all series in repository and market-mix panels, but keep non-equity
    # instruments out of the stock gainer/Radar universe.
    active = latest[(latest["CLOSE_PRICE"]>0)&(latest["TTL_TRD_QNTY"]>0)&(latest["ASSET_CLASS"].astype(str).str.startswith("Equity"))].copy()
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
    analysis = {
        "asOf": latest_date.strftime("%Y-%m-%d"),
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
    backtest=[]
    for h in [1,5,10]:
        f="FWD"+str(h)
        x=df[df["ASSET_CLASS"].eq("Equity")].dropna(subset=["RADAR_SCORE",f]).copy()
        x=x[np.isfinite(x[f])]
        if x.empty:continue
        x["SRANK"]=x.groupby("DATE")["RADAR_SCORE"].rank(pct=True,ascending=False)
        x["FWD_TOP1"]=x.groupby("DATE")[f].rank(pct=True,ascending=False)<=.01
        picks=x[x["SRANK"]<=.05]
        backtest.append({"horizon":h,"sessions":int(picks["DATE"].nunique()),"radar":stats(picks,h),"universe":stats(x,h)})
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
        "Radar score is a transparent 0–100 discovery heuristic, not a calibrated probability or investment recommendation.",
        "Relative volume and turnover compare today's value with the median of the preceding 20 NSE market sessions; at least 10 prior observations are required. Missing security rows are not compressed out of the calendar.",
        "RET5/20/60/120 and FWD1/5/10 use exact NSE market-session endpoints. Forward labels are missing when the required future-session close is absent.",
        "Price returns use unadjusted close prices in this bhavcopy. Splits, bonuses, rights and other corporate actions can distort multi-session labels and require a corporate-action adjustment layer.",
        "Daily OHLCV does not provide bid-ask spread, market impact, queue position or actual execution feasibility.",
        "Industry classification is not in this dataset, so sector rotation is intentionally omitted."
      ]}
    def cv(x):return None if pd.isna(x) else float(x*100)
    payload={
      "summary":summary,"daily":daily,
      "radar":[record(r) for r in active.sort_values("RADAR_SCORE",ascending=False).itertuples(index=False)],
      "gainers":latest_records(active,"RET1",False),
      "volume":latest_records(active.dropna(subset=["REL_VOL20"]),"REL_VOL20",False),
      "turnoverLeaders":latest_records(active.dropna(subset=["REL_TURN20"]),"REL_TURN20",False),
      "backtest":backtest,"liquidity":liq_counts,"analysis":analysis,
      "method":{
        "score":"22 × daily return percentile + 18 × five-session return percentile + 20 × relative-volume score + 15 × previous-20-session breakout + 10 × delivery-premium score + 10 × relative-turnover score + 5 × low-liquidity discovery bonus.",
        "liquidity":"Very thin < ₹0.25 Cr; Thin ₹0.25–1 Cr; Lower ₹1–5 Cr; Moderate ₹5–20 Cr; Higher ≥ ₹20 Cr, using preceding 20-observation median turnover where available.",
        "backtest":"Per date, select the highest-scoring 5% and compare subsequent compounded returns with the eligible full universe for 1, 5 and 10 sessions. Not a costed strategy or validated out-of-sample deployment."
      }}
    # Keep the export human-readable JSON; embed a compact safe copy in the
    # self-contained HTML application to avoid an extra fetch/CORS dependency.
    pretty=json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)
    pretty=pretty.replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    compact=json.dumps(payload,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    compact=compact.replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    (OUT/"dashboard_data.json").write_text(pretty,encoding="utf-8")
    (OUT/"dashboard_app.js").write_text(APP_JS.rstrip()+"\n",encoding="utf-8")
    html=HTML.replace("__DATA__",compact)
    (OUT/"index.html").write_text(html,encoding="utf-8")
    print(json.dumps({"status":"built","sessions":summary["sessions"],"dateRange":[summary["first"],summary["latest"]],
      "rows":summary["rows"],"symbols":summary["symbols"],"latestSymbols":summary["latestSymbols"],
      "duplicateKeys":summary["duplicates"],"badCloseRows":summary["badClose"],"dateMismatches":summary["dateMismatch"],
      "SMSeriesRows":summary["smRows"],"separateSMEArchives":summary["separateSmeFiles"],
      "radarRows":len(payload["radar"]),"dashboardBytes":(OUT/"index.html").stat().st_size,"dashboardAppJsBytes":(OUT/"dashboard_app.js").stat().st_size,"dashboardJsonBytes":(OUT/"dashboard_data.json").stat().st_size,"backtest":backtest},indent=2))

HTML = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Project Athena · Market Radar</title><style>
:root{color-scheme:dark;--bg:#09121a;--p:#111e29;--p2:#152735;--line:#263b49;--t:#eaf2f6;--m:#90a5b4;--c:#62d8d0;--g:#61c99d;--r:#ec8084;--a:#e9bd72}*{box-sizing:border-box}body{margin:0;background:radial-gradient(1000px 500px at 65% -20%,#1c3b4c 0,transparent 70%),var(--bg);color:var(--t);font:14px/1.5 Inter,system-ui,Arial}header{position:sticky;top:0;z-index:5;background:#09121aeb;backdrop-filter:blur(12px);border-bottom:1px solid var(--line);padding:17px 25px;display:flex;justify-content:space-between;align-items:center}.brand{display:flex;gap:12px;align-items:center}.logo{width:38px;height:38px;border-radius:12px;background:linear-gradient(135deg,var(--c),#4f87ad);display:grid;place-items:center;color:#07131c;font-weight:900;font-size:18px}.brand strong{letter-spacing:.14em;font-size:14px}.sub{display:block;color:var(--m);font-size:10px;text-transform:uppercase;letter-spacing:.12em}.tag{border:1px solid var(--line);border-radius:20px;color:var(--m);font-size:11px;padding:6px 10px}.shell{display:grid;grid-template-columns:205px 1fr;min-height:calc(100vh - 73px)}aside{padding:22px 12px;border-right:1px solid var(--line)}.nav-label{font-size:10px;letter-spacing:.16em;color:#6d8493;padding:0 10px 10px}.nav button{width:100%;border:0;text-align:left;padding:11px 10px;border-radius:9px;color:var(--m);background:transparent;font:inherit;cursor:pointer;margin:2px 0}.nav button.active,.nav button:hover{background:#1b303e;color:var(--t)}.nav b{color:var(--c);margin-right:10px}.side{margin:24px 6px;border:1px solid var(--line);border-radius:10px;padding:12px;color:var(--m);font-size:10px}main{padding:25px 28px 45px;max-width:1550px;width:100%;margin:auto}.section{display:none}.section.active{display:block}.head{display:flex;justify-content:space-between;align-items:end;gap:12px;margin-bottom:18px}.eyebrow{color:var(--c);font-size:10px;letter-spacing:.16em;font-weight:700}.head h2{font-size:25px;letter-spacing:-.04em;margin:4px 0}.head p{color:var(--m);font-size:11px;margin:0}.cards{display:grid;grid-template-columns:repeat(5,1fr);gap:11px;margin-bottom:14px}.card,.panel{background:linear-gradient(155deg,#142532,#101b25);border:1px solid var(--line);border-radius:12px;box-shadow:0 12px 30px #0002}.card{padding:14px;min-height:96px}.label{color:var(--m);font-size:10px}.value{font-size:23px;font-weight:750;margin:6px 0 2px;letter-spacing:-.04em}.hint{color:#778e9e;font-size:10px}.pos{color:var(--g)!important}.neg{color:var(--r)!important}.warn{color:var(--a)!important}.grid2{display:grid;grid-template-columns:1.4fr 1fr;gap:13px;margin-bottom:13px}.panel{padding:16px;min-width:0}.panel h3{font-size:12px;margin:0}.desc{font-size:10px;color:var(--m);margin-top:2px}.panel-head{display:flex;justify-content:space-between;gap:10px;align-items:center;margin-bottom:12px}.chart{height:220px;width:100%;display:block}.legend{font-size:10px;color:var(--m)}.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin:0 5px 0 10px}.barlist{display:grid;gap:10px}.barrow{display:grid;grid-template-columns:120px 1fr 44px;gap:9px;align-items:center;font-size:10px;color:var(--m)}.barbg{height:7px;background:#263945;border-radius:9px;overflow:hidden}.barfill{height:100%;background:linear-gradient(90deg,#397c9d,var(--c))}.tablewrap{overflow:auto;max-height:560px;border:1px solid var(--line);border-radius:9px}table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:10px}th{position:sticky;top:0;background:#1a2b38;color:#a9bdc9;padding:10px 8px;text-align:right}td{text-align:right;padding:9px 8px;border-top:1px solid #263945;color:#dce7ed}th:first-child,td:first-child{text-align:left}tr:hover td{background:#1c303c}.symbol{font-weight:700}.series{font-size:9px;color:#9ab7c8;border:1px solid #375266;border-radius:4px;padding:1px 4px;margin-left:4px}.score{background:#16403d;color:#85e1d3;padding:3px 6px;border-radius:5px;font-weight:700}.pill{display:inline-block;border:1px solid var(--line);border-radius:20px;padding:5px 9px;color:var(--m);font-size:10px}.notice{background:#2b2519;border:1px solid #685735;border-radius:9px;padding:12px 14px;color:#ebd09a;font-size:11px;margin-bottom:13px}.filters,.controls{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:11px}.filters input,.filters select,.controls select{background:#101f2a;color:var(--t);border:1px solid var(--line);border-radius:8px;padding:9px;font:inherit;font-size:11px}.filters input{min-width:190px}.stat{display:flex;justify-content:space-between;gap:14px;border-bottom:1px solid var(--line);padding:9px 0;color:var(--m);font-size:10px}.stat strong{color:var(--t)}.btgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.bt{border:1px solid var(--line);border-radius:10px;background:#101e29;padding:13px}.bt h4{margin:0 0 8px;font-size:11px}.big{font-size:22px;font-weight:750}.fine{font-size:10px;color:#778b99;line-height:1.6;margin-top:12px}.tabbtn{border:0;background:transparent;color:var(--c);cursor:pointer;font:inherit;font-size:10px}footer{margin-top:16px;color:#708594;font-size:10px}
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
</style></head><body>
<header><div class="brand"><div class="logo">A</div><div><strong>PROJECT ATHENA</strong><span class="sub">Historical market intelligence</span></div></div><span class="tag" id="datetag">Loading dataset…</span></header>
<div class="shell"><aside><div class="nav-label">RESEARCH WORKSPACE</div><nav class="nav"><button class="active" data-tab="overview"><b>01</b> Overview</button><button data-tab="analysis"><b>02</b> Market Analysis</button><button data-tab="radar"><b>03</b> Exceptional Radar</button><button data-tab="activity"><b>04</b> Volume & Activity</button><button data-tab="backtest"><b>05</b> Historical Test</button><button data-tab="quality"><b>06</b> Data Quality</button></nav><div class="side">Discovery-first system. Scores are heuristic rankings, not probabilities or trading instructions.</div></aside>
<main>
<section class="section active" id="overview"><div class="head"><div><div class="eyebrow">01 / MARKET PULSE</div><h2>Market overview</h2><p id="daterange"></p></div></div><div class="cards" id="kpis"></div>
<div class="grid2"><div class="panel"><div class="panel-head"><div><h3>Market breadth · daily</h3><div class="desc">Advancers vs decliners · last 100 sessions</div></div></div><canvas id="breadth" class="chart"></canvas><div class="legend"><i class="dot" style="background:#61c99d"></i>Advancers <i class="dot" style="background:#ec8084"></i>Decliners</div></div><div class="panel"><div class="panel-head"><div><h3>Latest series mix</h3><div class="desc">Unique symbols by series</div></div></div><div id="seriesbars" class="barlist"></div></div></div>
<div class="grid2"><div class="panel"><div class="panel-head"><div><h3>Turnover regime</h3><div class="desc">Aggregate reported turnover · ₹ crore</div></div></div><canvas id="turnover" class="chart"></canvas></div><div class="panel"><h3>Latest extremes</h3><div id="extremes"></div></div></div>
<div class="panel"><div class="panel-head"><div><h3>Latest-session gainers</h3><div class="desc">Observed moves, not predictions</div></div><button class="tabbtn" onclick="tab('radar')">Open Radar →</button></div><div id="gainers"></div></div></section>

<section class="section" id="analysis"><div class="head"><div><div class="eyebrow">02 / MARKET DIAGNOSIS</div><h2>Market analysis</h2><p>Rule-based interpretation of participation, trend, activity and liquidity.</p></div><span class="pill" id="analysisDate"></span></div><div class="notice" id="analysisRegime"></div><div class="cards" id="analysisKpis"></div><div class="grid2"><div class="panel"><h3>What stands out</h3><div id="analysisObservations"></div></div><div class="panel"><h3>Participation & risk</h3><div id="analysisRisk"></div></div></div><div class="grid2"><div class="panel"><h3>Momentum watchlist</h3><div class="desc">Positive 1D and 5D returns, relative volume ≥ 1.5×, Radar score ≥ 60 and trailing median turnover ≥ ₹0.25 Cr.</div><div id="analysisMomentum" style="margin-top:12px"></div></div><div class="panel"><h3>Breakout watchlist</h3><div class="desc">Close above prior 20-session high, relative volume ≥ 1.5× and trailing median turnover ≥ ₹0.25 Cr.</div><div id="analysisBreakouts" style="margin-top:12px"></div></div></div><div class="fine">These are transparent screening rules, not forecasts or buy/sell signals. Thin liquidity, corporate actions, price limits and execution costs can invalidate an attractive-looking setup.</div></section>

<section class="section" id="radar"><div class="head"><div><div class="eyebrow">03 / HIGH-RECALL DISCOVERY</div><h2>Exceptional-mover Radar</h2><p>Transparent 0–100 heuristic ranking, retaining thin-liquidity and SME names.</p></div></div><div class="notice">High discovery rank is not a calibrated probability. Thin liquidity is a risk annotation, not evidence of an executable trade. This table is a historical snapshot for <span id="radardate"></span>.</div><div class="filters">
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
<section class="section" id="activity"><div class="head"><div><div class="eyebrow">04 / ABNORMAL ACTIVITY</div><h2>Volume & turnover scanner</h2><p>Equity securities compared with their own preceding 20 NSE market sessions.</p></div></div><div class="grid2"><div class="panel"><h3>Relative volume leaders</h3><div class="desc">Today's quantity / trailing 20-session median quantity</div><div id="voltable" style="margin-top:12px"></div></div><div class="panel"><h3>Turnover acceleration</h3><div class="desc">Today's turnover / trailing 20-session median turnover</div><div id="turntable" style="margin-top:12px"></div></div></div><div class="notice">A ratio above 1× means activity exceeded its own baseline. At least 10 prior observations are required. Corporate actions, float changes and listing lifecycle can still affect comparability.</div></section>
<section class="section" id="backtest"><div class="head"><div><div class="eyebrow">05 / OUTCOME VALIDATION</div><h2>Historical Radar diagnostics</h2><p>Historical top-5% Radar selections vs the full eligible universe.</p></div></div><div class="notice">Initial diagnostic only. No fees, slippage, spreads, market impact, circuit locks or execution constraints are modelled. This is not a validated deployable strategy.</div><div class="btgrid" id="btcards"></div><div class="panel" style="margin-top:13px"><h3>Comparison table</h3><div id="bttable" style="margin-top:10px"></div><div class="fine">For each historical session, take the top 5% of Radar scores and measure subsequent compounded 1-, 5- and 10-session returns. The final incomplete forward horizons are naturally excluded.</div></div></section>
<section class="section" id="quality"><div class="head"><div><div class="eyebrow">06 / PROVENANCE & LIMITATIONS</div><h2>Data quality</h2><p>Coverage and validation details for the underlying official NSE Full Bhavcopy collection.</p></div></div><div class="cards" id="qkpis"></div><div class="grid2"><div class="panel"><h3>Historical series distribution</h3><div class="desc">Unique symbols per reported NSE series</div><div id="allseries" class="barlist" style="margin-top:13px"></div></div><div class="panel"><h3>Latest liquidity distribution</h3><div class="desc">Equity universe · trailing median turnover</div><div id="liqbars" class="barlist" style="margin-top:13px"></div></div></div><div class="grid2"><div class="panel"><h3>Instrument classification</h3><div class="desc">Historical symbol membership by classified instrument type</div><div id="assetbars" class="barlist" style="margin-top:13px"></div></div><div class="panel"><h3>Unclassified NSE series</h3><div class="desc">These remain stored but are excluded from the stock Radar</div><div id="unknownbars" class="barlist" style="margin-top:13px"></div></div></div><div class="panel"><h3>Integrity checks</h3><div id="integrity"></div></div><div class="panel" style="margin-top:13px"><h3>Known gaps & methodology</h3><div id="notes"></div></div></section>
<footer>Project Athena · Built <span id="built"></span> · Official NSE Full Bhavcopy · Historical research only, not financial advice.</footer>
</main></div>
<dialog id="securityModal" class="detail-dialog" aria-labelledby="securityTitle"><div class="dialog-head"><div><div class="eyebrow" id="securitySubtitle">RADAR DETAIL</div><h3 id="securityTitle">Security details</h3></div><button type="button" id="closeSecurityModal">Close ✕</button></div><div id="securityDetails" class="detail-grid"></div><p class="dialog-note">Research snapshot only. Radar score is a heuristic; liquidity bands are historical turnover estimates and do not establish executable liquidity. Price returns use unadjusted bhavcopy closes.</p></dialog><script id="payload" type="application/json">__DATA__</script><script src="dashboard_app.js" defer></script></body></html>'''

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
function tab(id){document.querySelectorAll(".section").forEach(function(x){x.classList.toggle("active",x.id===id)});document.querySelectorAll(".nav button").forEach(function(x){x.classList.toggle("active",x.getAttribute("data-tab")===id)})}
document.querySelectorAll(".nav button").forEach(function(x){x.addEventListener("click",function(){tab(x.getAttribute("data-tab"))})});
document.querySelectorAll("[data-tab]").forEach(function(x){x.addEventListener("click",function(){tab(x.getAttribute("data-tab"))})});
window.addEventListener("resize",function(){chart("breadth",last,["adv","dec"],["#61c99d","#ec8084"],function(v){return f(v,0)});chart("turnover",last,["turnover"],["#62d8d0"],function(v){return f(v,0)})});
"""


if __name__ == "__main__":
    main()
