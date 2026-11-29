"""Athena 3.2 accuracy engine: chronological baseline selection and frozen research ledger."""
from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path
from typing import Any
import numpy as np
import pandas as pd
from dashboard_metrics import add_market_session_features
from discovery_ensemble import build_discovery_ensemble
from prediction_engine import baseline_scores
from prediction_engine_v3 import add_prediction_features, rank_v3

METHODS = ("previous_session_momentum","three_to_five_session_momentum","turnover_surprise",
           "volume_surprise","breakout_only","simple_momentum_volume","athena_v3_ranker","athena_v2_discovery")
TRAIN_WINDOW, MIN_UNIVERSE = 60, 25

def load_amfi_snapshots(root: Path) -> list[dict]:
    manifest_path = root / "data/amfi_history/manifest.json"
    if not manifest_path.exists(): raise FileNotFoundError("AMFI point-in-time manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    snapshots = []
    for meta in manifest.get("snapshots", []):
        path = root / "data/amfi_history" / f"{meta['snapshot_id']}.json"
        if not path.exists(): raise FileNotFoundError(f"AMFI snapshot missing: {path.name}")
        item = json.loads(path.read_text(encoding="utf-8"))
        by_symbol: dict[str,list[dict]] = {}
        for row in item.get("rows", []):
            symbol = str(row.get("nse_symbol") or "").strip().upper()
            isin = str(row.get("isin") or "").strip().upper()
            if symbol and isin: by_symbol.setdefault(symbol, []).append(row)
        mapping = {}
        for symbol, rows in by_symbol.items():
            if len({r["isin"] for r in rows}) == 1: mapping[symbol] = rows[0]
        snapshots.append({"valid_from":pd.Timestamp(meta["valid_from_conservative"]),
                          "valid_to":pd.Timestamp(meta["valid_to"]), "id":meta["snapshot_id"],
                          "mapping":mapping})
    return sorted(snapshots, key=lambda x:x["valid_from"])

def load_price_panel(root: Path) -> pd.DataFrame:
    files = sorted((root/"data/normalized").glob("sec_bhavdata_full_*.parquet"))
    if not files: raise FileNotFoundError("No normalized NSE Parquet partitions found")
    frame = pd.concat([pd.read_parquet(p) for p in files], ignore_index=True, sort=False)
    frame.columns = [str(c).strip().upper() for c in frame.columns]
    if "EXCHANGE_DATE" not in frame: raise ValueError("Missing EXCHANGE_DATE")
    frame["DATE"] = pd.to_datetime(frame["EXCHANGE_DATE"], errors="coerce").dt.normalize()
    frame["SYMBOL"] = frame["SYMBOL"].astype(str).str.strip().str.upper()
    frame["SERIES"] = frame["SERIES"].astype(str).str.strip().str.upper()
    if "TURNOVER_CR" not in frame:
        if "TURNOVER_LACS" not in frame: raise ValueError("Missing turnover")
        frame["TURNOVER_CR"] = pd.to_numeric(frame["TURNOVER_LACS"], errors="coerce")/100.0
    frame = frame.dropna(subset=["DATE","SYMBOL","SERIES"])
    if frame.duplicated(["DATE","SYMBOL","SERIES"]).any(): raise ValueError("Duplicate date/symbol/series rows")
    return frame

def attach_point_in_time_universe(panel: pd.DataFrame, snapshots: list[dict]) -> pd.DataFrame:
    out = panel.copy()
    out["MARKET_CAP_CLASS"], out["ISIN"], out["AMFI_SNAPSHOT_ID"] = None, None, None
    for snap in snapshots:
        mask = out["DATE"].between(snap["valid_from"], snap["valid_to"])
        for symbol, row in snap["mapping"].items():
            idx = out.index[mask & out["SYMBOL"].eq(symbol)]
            if len(idx):
                out.loc[idx,"MARKET_CAP_CLASS"] = row.get("category")
                out.loc[idx,"ISIN"] = row.get("isin")
                out.loc[idx,"AMFI_SNAPSHOT_ID"] = snap["id"]
    out["PIT_ELIGIBLE"] = (out["MARKET_CAP_CLASS"].isin(["Small Cap","Mid Cap"])
        & out["SERIES"].eq("EQ") & out["ASSET_CLASS"].eq("Equity")
        & out["ISIN"].astype("string").str.fullmatch(r"INE[A-Z0-9]{9}",na=False))
    return out

def _v2_scores(day: pd.DataFrame) -> pd.Series:
    rows = build_discovery_ensemble(day, lambda r:{"symbol":str(r.SYMBOL),"series":str(r.SERIES)}, limit=len(day))
    lookup = {(r["symbol"],r["series"]):float(r["score"]) for r in rows}
    return pd.Series([lookup.get((str(r.SYMBOL),str(r.SERIES)),np.nan) for r in day.itertuples()],
                     index=day.index,dtype=float)

def score_methods(day: pd.DataFrame) -> dict[str,pd.Series]:
    scores = baseline_scores(day)
    ranked = rank_v3(add_prediction_features(day))
    scores["athena_v3_ranker"] = ranked["V3_SCORE"].reindex(day.index)
    scores["athena_v2_discovery"] = _v2_scores(day)
    return {name:scores[name].reindex(day.index) for name in METHODS}

def evaluate_one(day: pd.DataFrame, score: pd.Series, k: int=10) -> dict|None:
    valid = day.dropna(subset=["FWD1"]).copy()
    if len(valid)<MIN_UNIVERSE: return None
    score = pd.to_numeric(score.reindex(valid.index),errors="coerce")
    order = pd.DataFrame({"score":score,"symbol":valid["SYMBOL"].astype(str),
                          "series":valid["SERIES"].astype(str)},index=valid.index)
    if order["score"].notna().sum() == 0: return None
    selected_idx = order.dropna(subset=["score"]).sort_values(["score","symbol","series"],ascending=[False,True,True],
                                     na_position="last",kind="mergesort").head(min(k,len(valid))).index
    truth_idx = valid.sort_values(["FWD1","SYMBOL"],ascending=[False,True],kind="mergesort").head(min(k,len(valid))).index
    selected = valid.loc[selected_idx]
    returns = pd.to_numeric(selected["FWD1"],errors="coerce")
    hits = len(set(selected_idx)&set(truth_idx))
    gains = np.maximum(pd.to_numeric(valid["FWD1"],errors="coerce").to_numpy(),0.0)
    positions = valid.index.get_indexer(selected_idx)
    discounts = 1.0/np.log2(np.arange(2,len(positions)+2))
    dcg = float(np.sum(gains[positions]*discounts))
    ideal = np.sort(gains)[::-1][:len(positions)]
    idcg = float(np.sum(ideal*discounts))
    return {"n":int(len(valid)),"precision":hits/max(1,k),
            "recall":hits/max(1,len(truth_idx)),"ndcg":dcg/idcg if idcg>0 else 0.0,
            "positive_hit_rate":float(returns.gt(0).mean()),"gt3_hit_rate":float(returns.gt(.03).mean()),
            "gt5_hit_rate":float(returns.gt(.05).mean()),"mean_return":float(returns.mean()),
            "median_return":float(returns.median()),"k":k}

def select_model(history: dict[str,list[dict]]) -> str|None:
    eligible={n:r[-TRAIN_WINDOW:] for n,r in history.items() if len(r)>=TRAIN_WINDOW}
    if not eligible:return None
    return sorted(eligible,key=lambda n:(-float(np.mean([x["precision"] for x in eligible[n]])),n))[0]

def _round_or_none(value: Any):
    try:return round(float(value),6) if pd.notna(value) and np.isfinite(float(value)) else None
    except (TypeError,ValueError):return None

def make_current_candidates(day: pd.DataFrame, score: pd.Series, model: str, as_of: str) -> list[dict]:
    order=pd.DataFrame({"score":pd.to_numeric(score.reindex(day.index),errors="coerce"),
                        "symbol":day["SYMBOL"].astype(str),"series":day["SERIES"].astype(str)},index=day.index)
    order=order.dropna(subset=["score"]).sort_values(["score","symbol","series"],ascending=[False,True,True],na_position="last",kind="mergesort")
    result=[]
    for rank,idx in enumerate(order.head(10).index,start=1):
        row=day.loc[idx]; turnover=row.get("LIQUIDITY_MED20_CR")
        result.append({"rank":rank,"symbol":str(row["SYMBOL"]),"series":str(row["SERIES"]),
            "isin":str(row["ISIN"]),"marketCapClass":str(row["MARKET_CAP_CLASS"]),
            "rankingScore":_round_or_none(order.loc[idx,"score"]),
            "scoreType":"Uncalibrated research ranking; not probability or expected return",
            "ret1":_round_or_none(row.get("RET1")),"ret5":_round_or_none(row.get("RET5")),
            "ret20":_round_or_none(row.get("RET20")),"relativeVolume20":_round_or_none(row.get("REL_VOL20")),
            "relativeTurnover20":_round_or_none(row.get("REL_TURN20")),
            "medianTurnoverCr20":_round_or_none(turnover),"breakout20":bool(row.get("BREAK20")==1),
            "riskFlags":(["Thin liquidity"] if pd.notna(turnover) and float(turnover)<1 else [])
                +(["Activity baseline incomplete"] if pd.isna(row.get("REL_VOL20")) or pd.isna(row.get("REL_TURN20")) else []),
            "asOf":as_of,"model":model,"researchOnly":True})
    return result

def _summarize(rows: list[dict]) -> dict:
    keys={"precision":"precision@10","recall":"recall@10","ndcg":"ndcg@10",
          "positive_hit_rate":"positiveHitRate@10","gt3_hit_rate":"gt3HitRate@10",
          "gt5_hit_rate":"gt5HitRate@10","mean_return":"meanReturn@10","median_return":"medianReturn@10"}
    if not rows:return {"sessions":0,**{v:None for v in keys.values()}}
    return {"sessions":len(rows),**{label:float(np.mean([r[key] for r in rows])) for key,label in keys.items()}}

def freeze_batch(output_dir: Path, batch: dict) -> dict:
    daily = output_dir / 'daily'
    daily.mkdir(parents=True, exist_ok=True)
    dated = daily / (str(batch['asOf']) + '.json')
    if dated.exists():
        frozen = json.loads(dated.read_text(encoding='utf-8'))
        if frozen.get('asOf') != batch['asOf']:
            raise ValueError('Existing frozen batch has a mismatched date')
    else:
        canonical = json.dumps(batch, sort_keys=True, ensure_ascii=False, allow_nan=False)
        batch['batchId'] = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
        dated.write_text(json.dumps(batch, indent=2, ensure_ascii=False, allow_nan=False) + chr(10), encoding='utf-8')
        frozen = batch
    (output_dir / 'current.json').write_text(json.dumps(frozen, indent=2, ensure_ascii=False, allow_nan=False) + chr(10), encoding='utf-8')
    return frozen

def run(root: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True,exist_ok=True)
    snapshots=load_amfi_snapshots(root)
    prices=load_price_panel(root)
    panel=add_market_session_features(prices)
    panel=attach_point_in_time_universe(panel,snapshots)
    eligible=panel.loc[panel["PIT_ELIGIBLE"]].copy()
    if eligible.empty:raise ValueError("No point-in-time AMFI Small/Mid EQ observations matched")
    eligible["DATE"]=pd.to_datetime(eligible["DATE"]).dt.normalize()
    eligible=eligible.sort_values(["DATE","SYMBOL","SERIES"]).reset_index(drop=True)
    history={name:[] for name in METHODS}; oos={name:[] for name in METHODS}; adaptive=[]
    evaluated_dates=[]; latest_date=pd.Timestamp(eligible["DATE"].max())
    latest_day=eligible.loc[eligible["DATE"].eq(latest_date)].copy()
    for date,day in eligible.groupby("DATE",sort=True):
        day=day.copy()
        if len(day)<MIN_UNIVERSE:continue
        scores=score_methods(day)
        if day["FWD1"].notna().sum()<MIN_UNIVERSE:continue
        per={}
        for name in METHODS:
            metrics=evaluate_one(day,scores[name],10)
            if metrics is not None:per[name]=metrics
        if len(evaluated_dates)>=TRAIN_WINDOW:
            chosen=select_model(history)
            if chosen and chosen in per:
                adaptive.append({"date":pd.Timestamp(date).date().isoformat(),"selected_model":chosen,**per[chosen]})
            for name,metrics in per.items():oos[name].append({"date":pd.Timestamp(date).date().isoformat(),**metrics})
        for name,metrics in per.items():history[name].append(metrics)
        evaluated_dates.append(pd.Timestamp(date))
    selected=select_model(history) or "simple_momentum_volume"
    latest_scores=score_methods(latest_day)
    candidates=make_current_candidates(latest_day,latest_scores[selected],selected,latest_date.date().isoformat())
    batch={'schemaVersion':1,'asOf':latest_date.date().isoformat(),'targetSession':None,
      'createdAtUtc':pd.Timestamp.now(tz='UTC').isoformat(),'selectedModel':selected,
      'selectionMetric':'Trailing 60-session Precision@10','candidates':candidates,
      'probabilities':False,'predictedReturns':False,'paperTradeEligible':False,'status':'frozen_research_only'}
    batch=freeze_batch(output_dir,batch)
    summaries={name:_summarize(rows) for name,rows in oos.items()}
    best=sorted([(n,v["precision@10"]) for n,v in summaries.items() if v["precision@10"] is not None],
                key=lambda x:(-x[1],x[0]))[0][0] if any(v["precision@10"] is not None for v in summaries.values()) else None
    blockers=[
        "Historical symbol/ISIN changes and monthly new listings are not independently audited; AMFI symbol matches are provisional.",
        "Forward labels use unadjusted NSE close; corporate-action-adjusted returns are not verified.",
        "A locked chronological holdout has not been reserved and passed after model selection.",
        "Spread, slippage, market impact and execution costs are not modelled.",
    ]
    if len(adaptive)<60:blockers.append("Fewer than 60 adaptive out-of-sample sessions were evaluated.")
    report={"schemaVersion":1,"engine":"Athena 3.2 Accuracy Engine","status":"provisional_research_only",
      "generatedAtUtc":pd.Timestamp.now(tz="UTC").isoformat(),
      "coverage":{"price_sessions":int(panel["DATE"].nunique()),"first_price_session":panel["DATE"].min().date().isoformat(),
        "last_price_session":panel["DATE"].max().date().isoformat(),"pit_eligible_sessions":int(eligible["DATE"].nunique()),
        "pit_eligible_rows":int(len(eligible)),"latest_eligible_universe":int(len(latest_day)),
        "amfi_snapshots":[s["id"] for s in snapshots]},
      "selectionPolicy":{"primaryMetric":"Trailing 60-session mean Precision@10",
        "selection":"Chronological; current date excluded from its own model selection",
        "selectedModelForLatestSession":selected,"bestStaticBaselineOnOOS":best},
      "walkForward":{"trainingWindowSessions":TRAIN_WINDOW,"outOfSampleSessions":len(adaptive),
        "adaptivePrecisionAt10":_summarize(adaptive),"methodComparison":summaries,"adaptiveSelectionHistory":adaptive},
      "latestResearchBatch":batch,
      "releaseGate":{"ready":False,"reasons":blockers},
      "methodology":["Features are calculated only from information available at each forecast close.",
        "AMFI category is joined by conservative snapshot effective date and unique symbol/ISIN mapping.",
        "Adaptive selector chooses among independent methods using only the preceding 60 labelled sessions.",
        "V2 discovery, V3 ranker and six simple baselines are compared independently.",
        "No ranking score is interpreted as probability or expected return."]}
    (output_dir/"accuracy_report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+"\\n",encoding="utf-8")
    (output_dir/"latest_research_batch.json").write_text(json.dumps(report["latestResearchBatch"],indent=2,ensure_ascii=False,allow_nan=False)+"\\n",encoding="utf-8")
    return report

def main()->int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-dir",type=Path,default=Path("artifacts/accuracy"))
    args=parser.parse_args(); report=run(args.root,args.output_dir)
    print(json.dumps({"status":report["status"],"priceSessions":report["coverage"]["price_sessions"],
      "latestSession":report["coverage"]["last_price_session"],"eligibleSessions":report["coverage"]["pit_eligible_sessions"],
      "oosSessions":report["walkForward"]["outOfSampleSessions"],
      "selectedModel":report["selectionPolicy"]["selectedModelForLatestSession"],
      "top10":[r["symbol"] for r in report["latestResearchBatch"]["candidates"]],
      "releaseGate":report["releaseGate"]},indent=2))
    return 0

if __name__=="__main__":raise SystemExit(main())
