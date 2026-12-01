"""Leakage-aware ML ensemble for Indian cash-equity ranking."""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

IDENTITY=["DATE","SYMBOL","SERIES","ISIN"]
FEATURES=["RET1","RET3","RET5","RET10","RET20","RET60","REL_VOL20","REL_TURN20","BREAK20","CLOSE_LOCATION","RSI14","MACD_HIST","ATR_PCT","BB_ZSCORE","STOCH_K","OBV_TREND20","DELIVERY_PREMIUM","SECTOR_RET5","NIFTY_RET5","INDIA_VIX_CHANGE"]
TARGET="FWD1_ADJ"

@dataclass(frozen=True)
class ModelPolicy:
    min_train_sessions:int=120
    min_test_sessions:int=20
    embargo_sessions:int=5
    top_k:int=10
    random_state:int=42
    def __post_init__(self):
        if self.min_train_sessions<30 or self.min_test_sessions<1 or self.embargo_sessions<1 or self.top_k<1:
            raise ValueError("Invalid chronological validation policy")

def validate_panel(panel:pd.DataFrame)->pd.DataFrame:
    required=set(IDENTITY+["PIT_ELIGIBLE","MARKET_CAP_CLASS","ASSET_CLASS","CORPORATE_ACTION_ADJUSTED",TARGET]+FEATURES)
    missing=required-set(panel.columns)
    if missing: raise ValueError("Missing model-panel fields: "+", ".join(sorted(missing)))
    out=panel.copy()
    out["DATE"]=pd.to_datetime(out["DATE"],errors="coerce").dt.normalize()
    if out["DATE"].isna().any(): raise ValueError("Invalid DATE")
    if out.duplicated(["DATE","SYMBOL","SERIES"]).any(): raise ValueError("Duplicate DATE/SYMBOL/SERIES rows")
    out=out.loc[out["PIT_ELIGIBLE"].fillna(False).astype(bool)
        &out["CORPORATE_ACTION_ADJUSTED"].fillna(False).astype(bool)
        &out["SERIES"].astype(str).str.upper().eq("EQ")
        &out["ASSET_CLASS"].astype(str).eq("Equity")
        &out["MARKET_CAP_CLASS"].astype(str).isin(["Small Cap","Mid Cap"])
        &out["ISIN"].astype(str).str.fullmatch(r"INE[A-Z0-9]{9}",na=False)].copy()
    for c in FEATURES+[TARGET]:
        out[c]=pd.to_numeric(out[c],errors="coerce").replace([np.inf,-np.inf],np.nan)
    return out

def _models(seed):
    return {
      "ridge":make_pipeline(SimpleImputer(strategy="median"),StandardScaler(),Ridge(alpha=10)),
      "extra_trees":make_pipeline(SimpleImputer(strategy="median"),ExtraTreesRegressor(n_estimators=200,min_samples_leaf=3,max_features=.8,n_jobs=-1,random_state=seed)),
      "random_forest":make_pipeline(SimpleImputer(strategy="median"),RandomForestRegressor(n_estimators=200,min_samples_leaf=4,max_features=.8,n_jobs=-1,random_state=seed)),
      "hist_gradient_boosting":make_pipeline(SimpleImputer(strategy="median"),HistGradientBoostingRegressor(max_iter=120,learning_rate=.05,max_leaf_nodes=15,l2_regularization=2,random_state=seed)),
    }

def _metric(day,score,k):
    d=day.loc[day[TARGET].notna()&score.notna()].copy()
    d["_score"]=score.reindex(d.index)
    if d.empty:return {"n":0}
    k=min(k,len(d)); chosen=d.nlargest(k,"_score"); actual=set(d.nlargest(k,TARGET).index)
    returns=chosen[TARGET]
    return {"n":len(d),"precision_at_k":len(actual&set(chosen.index))/k,
      "mean_forward_return_pct":float(returns.mean()*100),
      "positive_hit_rate":float((returns>0).mean()),
      "gt3_hit_rate":float((returns>.03).mean()),"gt5_hit_rate":float((returns>.05).mean())}

def walk_forward_validate(panel:pd.DataFrame,policy:ModelPolicy=ModelPolicy())->dict:
    data=validate_panel(panel)
    if data.empty:return {"status":"blocked_no_audited_indian_equity_panel","sessions":0,"methods":{}}
    dates=sorted(data.DATE.unique())
    need=policy.min_train_sessions+policy.embargo_sessions+policy.min_test_sessions
    if len(dates)<need:return {"status":"blocked_insufficient_chronological_history","sessions":len(dates),"required_sessions":need,"methods":{}}
    names=["previous_session_momentum","five_session_momentum","volume_surprise","breakout_only","ridge","extra_trees","random_forest","hist_gradient_boosting","ensemble"]
    rows={n:[] for n in names};splits=[]
    for start in range(policy.min_train_sessions+policy.embargo_sessions,len(dates),policy.min_test_sessions):
        train_dates=dates[:start-policy.embargo_sessions];test_dates=dates[start:start+policy.min_test_sessions]
        train=data.loc[data.DATE.isin(train_dates)].dropna(subset=[TARGET]);test=data.loc[data.DATE.isin(test_dates)].copy()
        if train.DATE.nunique()<policy.min_train_sessions or test.empty:continue
        preds={}
        for name,model in _models(policy.random_state).items():
            model.fit(train[FEATURES],train[TARGET]);preds[name]=pd.Series(model.predict(test[FEATURES]),index=test.index)
        rank=pd.DataFrame({n:s.rank(pct=True) for n,s in preds.items()})
        preds["ensemble"]=rank.mean(axis=1)
        preds.update({"previous_session_momentum":test.RET1,"five_session_momentum":test.RET5,"volume_surprise":test.REL_VOL20,"breakout_only":test.BREAK20})
        for date,day in test.groupby("DATE",sort=True):
            for name,score in preds.items():rows[name].append({"date":str(pd.Timestamp(date).date()),**_metric(day,score.reindex(day.index),policy.top_k)})
        splits.append({"train_end":str(pd.Timestamp(max(train_dates)).date()),"test_start":str(pd.Timestamp(min(test_dates)).date()),"train_rows":len(train),"test_rows":len(test)})
    summary={}
    for name,vals in rows.items():
        valid=[x for x in vals if x["n"]]
        summary[name]={"test_sessions":len(valid)}
        for metric in ["precision_at_k","mean_forward_return_pct","positive_hit_rate","gt3_hit_rate","gt5_hit_rate"]:
            summary[name][metric]=float(np.mean([x[metric] for x in valid])) if valid else None
    baseline=[summary[n]["mean_forward_return_pct"] for n in names[:4] if summary[n]["mean_forward_return_pct"] is not None]
    ens=summary["ensemble"]["mean_forward_return_pct"]
    summary["ensemble"]["beats_best_baseline"]=bool(ens is not None and baseline and ens>max(baseline))
    return {"status":"evaluated" if splits else "blocked_no_valid_splits","sessions":len(dates),"top_k":policy.top_k,"target":"next-session corporate-action-adjusted close-to-close return","feature_columns":FEATURES,"methods":summary,"splits":splits,"warning":"Research validation only; profitability requires realistic transaction costs and a locked holdout."}

def fit_latest_ensemble(panel:pd.DataFrame,policy:ModelPolicy=ModelPolicy())->dict:
    data=validate_panel(panel);dates=sorted(data.DATE.unique());need=policy.min_train_sessions+policy.embargo_sessions
    if len(dates)<need:return {"status":"blocked_insufficient_history","candidates":[]}
    latest=dates[-1];train=data.loc[data.DATE.isin(dates[:-policy.embargo_sessions])].dropna(subset=[TARGET]);current=data.loc[data.DATE.eq(latest)].copy()
    if train.DATE.nunique()<policy.min_train_sessions or current.empty:return {"status":"blocked_no_eligible_training_or_current_cross_section","candidates":[]}
    ranks=[]
    for model in _models(policy.random_state).values():
        model.fit(train[FEATURES],train[TARGET]);ranks.append(pd.Series(model.predict(current[FEATURES]),index=current.index).rank(pct=True))
    current["RANK_SCORE"]=pd.concat(ranks,axis=1).mean(axis=1);current["RANK"]=current.RANK_SCORE.rank(ascending=False,method="first").astype(int)
    current=current.sort_values(["RANK","SYMBOL"])
    return {"status":"research_rank_only","forecast_date":str(pd.Timestamp(latest).date()),"probabilities":None,"predicted_returns":None,"candidates":current[["SYMBOL","ISIN","MARKET_CAP_CLASS","RANK","RANK_SCORE"]].to_dict("records")}

def release_gate(*,point_in_time_universe_audited:bool,corporate_actions_adjusted:bool,out_of_sample_sessions:int,beats_best_baseline:bool,locked_holdout_passed:bool,calibrated_probabilities_passed:bool=False)->dict:
    reasons=[]
    if not point_in_time_universe_audited:reasons.append("Point-in-time AMFI universe audit incomplete")
    if not corporate_actions_adjusted:reasons.append("Corporate-action-adjusted labels not verified")
    if out_of_sample_sessions<60:reasons.append("Fewer than 60 out-of-sample sessions")
    if not beats_best_baseline:reasons.append("Ensemble has not beaten strongest simple baseline")
    if not locked_holdout_passed:reasons.append("Locked chronological holdout has not passed")
    return {"ready":not reasons,"reasons":reasons,"probabilities_allowed":bool(not reasons and calibrated_probabilities_passed)}
