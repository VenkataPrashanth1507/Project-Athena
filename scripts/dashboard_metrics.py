"""Session-aligned feature engineering for Project Athena."""
from __future__ import annotations
import numpy as np
import pandas as pd

KEY = ["SYMBOL", "SERIES"]
HISTORICAL_WINDOWS = (5, 20, 60, 120)
FORWARD_WINDOWS = (1, 5, 10)

def liquidity_band(value):
    if value is None or pd.isna(value): return "Insufficient history"
    if value < 0.25: return "Very thin"
    if value < 1: return "Thin"
    if value < 5: return "Lower liquidity"
    if value < 20: return "Moderate"
    return "Higher liquidity"

def add_market_session_features(df: pd.DataFrame) -> pd.DataFrame:
    """Compute all lags and forward labels on the shared exchange-session calendar."""
    required = set(KEY + ["DATE", "PREV_CLOSE", "HIGH_PRICE", "CLOSE_PRICE",
                          "TTL_TRD_QNTY", "TURNOVER_CR"])
    missing = required - set(df.columns)
    if missing: raise ValueError("Missing feature inputs: " + ", ".join(sorted(missing)))
    source = df.copy()
    source["DATE"] = pd.to_datetime(source["DATE"], errors="coerce").dt.normalize()
    if source["DATE"].isna().any(): raise ValueError("DATE contains invalid values")
    if source.duplicated(["DATE"] + KEY).any():
        raise ValueError("Duplicate DATE/SYMBOL/SERIES rows must be reconciled before feature engineering")
    sessions = pd.DatetimeIndex(sorted(source["DATE"].unique()))
    output = []
    for _, group in source.groupby(KEY, sort=False, observed=True):
        indexed = group.set_index("DATE").sort_index().copy()
        indexed["__OBSERVED__"] = True
        x = indexed.reindex(sessions)
        x.index.name = "DATE"
        close = pd.to_numeric(x["CLOSE_PRICE"], errors="coerce")
        prev = pd.to_numeric(x["PREV_CLOSE"], errors="coerce")
        high = pd.to_numeric(x["HIGH_PRICE"], errors="coerce")
        volume = pd.to_numeric(x["TTL_TRD_QNTY"], errors="coerce")
        turnover = pd.to_numeric(x["TURNOVER_CR"], errors="coerce")
        x["RET1"] = close.div(prev.where(prev > 0)).sub(1)
        # Lagged realised volatility: current-session return is excluded so
        # every feature is knowable before the session being ranked.
        x["VOLATILITY20"] = (
            pd.to_numeric(x["RET1"], errors="coerce")
            .shift(1).rolling(20, min_periods=10).std(ddof=0)
        )
        for h in HISTORICAL_WINDOWS:
            base = close.shift(h)
            x[f"RET{h}"] = close.div(base.where(base > 0)).sub(1)
        for h in FORWARD_WINDOWS:
            target = close.shift(-h)
            x[f"FWD{h}"] = target.div(close.where(close > 0)).sub(1)
        x["VOL_MED20"] = volume.shift(1).rolling(20, min_periods=10).median()
        x["TURN_MED20"] = turnover.shift(1).rolling(20, min_periods=10).median()
        x["HIGH20_PREV"] = high.shift(1).rolling(20, min_periods=10).max()
        if "DELIV_PER" in x.columns:
            delivery = pd.to_numeric(x["DELIV_PER"], errors="coerce")
            x["DELIV_MED20"] = delivery.shift(1).rolling(20, min_periods=10).median()
            x["DELIV_PREMIUM"] = delivery.div(x["DELIV_MED20"].replace(0, np.nan))
        else:
            x["DELIV_MED20"] = np.nan
            x["DELIV_PREMIUM"] = np.nan
        x["REL_VOL20"] = volume.div(x["VOL_MED20"].replace(0, np.nan))
        x["REL_TURN20"] = turnover.div(x["TURN_MED20"].replace(0, np.nan))
        x["BREAK20"] = close.gt(x["HIGH20_PREV"]).astype(float).where(x["HIGH20_PREV"].notna() & close.notna())
        # Do not substitute today's turnover when a trailing baseline is missing.
        x["LIQUIDITY_MED20_CR"] = x["TURN_MED20"]
        x["LIQUIDITY_BAND"] = x["LIQUIDITY_MED20_CR"].map(liquidity_band)

        # NSE's official series legend separates equity shares/ETFs from debt,
        # government securities, mutual funds, REITs and InvITs. Keep every
        # source row, but only recognised equity series compete in the stock Radar.
        # Reindexed missing sessions carry <NA> series. Convert to a plain,
        # non-null string series before building NumPy's boolean condition arrays.
        series = x["SERIES"].fillna("").astype(str).str.upper()
        partly_paid_equity = series.str.match(r"^[EX][0-9A-Z]$").to_numpy(dtype=bool)
        equity = (series.isin(["EQ", "BE", "BZ", "SM", "ST", "SZ"]) |
                  pd.Series(partly_paid_equity, index=x.index)).to_numpy(dtype=bool)
        be_ambiguous = series.eq("BE").to_numpy(dtype=bool)
        x["ASSET_CLASS"] = np.select(
            [be_ambiguous,
             equity,
             series.isin(["MF", "ME"]).to_numpy(dtype=bool),
             series.isin(["GB", "GS", "SG", "TB"]).to_numpy(dtype=bool),
             series.isin(["IV", "ID"]).to_numpy(dtype=bool),
             series.isin(["RR", "RT"]).to_numpy(dtype=bool)],
            ["Equity / rights-entitlement ambiguous (BE series)", "Equity",
             "Mutual fund", "Government / sovereign instrument", "InvIT", "REIT"],
            default="Other / unclassified")
        x["SERIES_GROUP"] = np.select(
            [series.eq("EQ").to_numpy(dtype=bool),
             series.isin(["BE", "BZ"]).to_numpy(dtype=bool),
             series.eq("SM").to_numpy(dtype=bool),
             series.isin(["ST", "SZ"]).to_numpy(dtype=bool), partly_paid_equity,
             series.isin(["MF", "ME"]).to_numpy(dtype=bool),
             series.isin(["GB", "GS", "SG", "TB"]).to_numpy(dtype=bool),
             series.isin(["IV", "ID"]).to_numpy(dtype=bool),
             series.isin(["RR", "RT"]).to_numpy(dtype=bool)],
            ["Mainboard equity", "Mainboard equity / BE series · rights-entitlement overlap", "SME equity",
             "SME equity · trade-to-trade", "Partly paid equity", "Mutual fund units",
             "Government / sovereign instrument", "InvIT units", "REIT units"],
            default="Other / unclassified")
        observed = x["__OBSERVED__"].notna()
        output.append(x.loc[observed].drop(columns=["__OBSERVED__"]).reset_index())
    if not output: raise ValueError("No observed security rows available for feature engineering")
    return pd.concat(output, ignore_index=True, sort=False).sort_values(KEY + ["DATE"]).reset_index(drop=True)
