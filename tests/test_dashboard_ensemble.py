from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from discovery_ensemble import build_discovery_ensemble


def record(row):
    return {
        "symbol": row.SYMBOL,
        "series": row.SERIES,
        "ret1": float(row.RET1 * 100) if pd.notna(row.RET1) else None,
        "relVol": float(row.REL_VOL20) if pd.notna(row.REL_VOL20) else None,
        "relTurn": float(row.REL_TURN20) if pd.notna(row.REL_TURN20) else None,
        "liquidity": row.LIQUIDITY_BAND,
        "medianTurnover": float(row.LIQUIDITY_MED20_CR) if pd.notna(row.LIQUIDITY_MED20_CR) else None,
    }


class DiscoveryEnsembleTests(unittest.TestCase):
    def make_universe(self):
        return pd.DataFrame([
            {"SYMBOL":"MOMO","SERIES":"EQ","RET1":.06,"RET5":.10,"RET20":.15,"REL_VOL20":1.1,"REL_TURN20":1.1,"BREAK20":0,"HIGH_PRICE":110,"LOW_PRICE":98,"CLOSE_PRICE":108,"LIQUIDITY_BAND":"Moderate","LIQUIDITY_MED20_CR":8.0},
            {"SYMBOL":"VOL","SERIES":"EQ","RET1":.03,"RET5":-.02,"RET20":-.04,"REL_VOL20":2.5,"REL_TURN20":1.1,"BREAK20":0,"HIGH_PRICE":105,"LOW_PRICE":97,"CLOSE_PRICE":104,"LIQUIDITY_BAND":"Moderate","LIQUIDITY_MED20_CR":3.0},
            {"SYMBOL":"BRK","SERIES":"EQ","RET1":.02,"RET5":.01,"RET20":.02,"REL_VOL20":1.4,"REL_TURN20":1.2,"BREAK20":1,"HIGH_PRICE":106,"LOW_PRICE":99,"CLOSE_PRICE":105,"LIQUIDITY_BAND":"Moderate","LIQUIDITY_MED20_CR":6.0},
            {"SYMBOL":"REV","SERIES":"EQ","RET1":.025,"RET5":-.08,"RET20":-.10,"REL_VOL20":1.0,"REL_TURN20":1.0,"BREAK20":0,"HIGH_PRICE":104,"LOW_PRICE":95,"CLOSE_PRICE":103,"LIQUIDITY_BAND":"Thin liquidity","LIQUIDITY_MED20_CR":.5},
            {"SYMBOL":"BZNAME","SERIES":"BZ","RET1":.09,"RET5":.15,"RET20":.20,"REL_VOL20":3.0,"REL_TURN20":3.0,"BREAK20":1,"HIGH_PRICE":112,"LOW_PRICE":99,"CLOSE_PRICE":111,"LIQUIDITY_BAND":"Moderate","LIQUIDITY_MED20_CR":12.0},
            {"SYMBOL":"NONE","SERIES":"EQ","RET1":-.02,"RET5":-.03,"RET20":-.04,"REL_VOL20":.8,"REL_TURN20":.7,"BREAK20":0,"HIGH_PRICE":100,"LOW_PRICE":96,"CLOSE_PRICE":97,"LIQUIDITY_BAND":"Moderate","LIQUIDITY_MED20_CR":4.0},
        ])

    def test_independent_agents_surface_distinct_discoveries(self):
        results = build_discovery_ensemble(self.make_universe(), record)
        symbols = {row["symbol"] for row in results}
        self.assertTrue({"MOMO", "VOL", "BRK", "REV", "BZNAME"}.issubset(symbols))
        self.assertNotIn("NONE", symbols)
        self.assertTrue(all(row["evidenceComponents"] == len(row["evidenceFamilies"]) for row in results))

    def test_correlated_momentum_signals_count_as_one_evidence_family(self):
        frame = self.make_universe().iloc[[0]].copy()
        results = build_discovery_ensemble(frame, record)
        self.assertEqual(results[0]["evidenceComponents"], 1)
        self.assertEqual(results[0]["evidenceFamilies"], ["Price trend"])
        self.assertEqual(set(results[0]["evidenceAgents"]), {"Momentum", "Emerging trend"})

    def test_scores_are_not_probabilities_and_research_mode_never_trades(self):
        results = build_discovery_ensemble(self.make_universe(), record)
        for row in results:
            self.assertGreaterEqual(row["score"], 0)
            self.assertLessEqual(row["score"], 100)
            self.assertIn("uncalibrated", row["scoreType"].lower())
            self.assertFalse(row["paperTradeEligible"])
            self.assertIn("research mode", row["tradeabilityStatus"])

    def test_bz_is_visible_but_never_promoted_above_radar_only(self):
        results = build_discovery_ensemble(self.make_universe(), record)
        bz = next(row for row in results if row["symbol"] == "BZNAME")
        self.assertEqual(bz["candidateTier"], "Tier 3 · Radar only")
        self.assertTrue(any("BZ" in flag for flag in bz["riskFlags"]))

    def test_missing_features_do_not_count_as_evidence(self):
        frame = self.make_universe().iloc[[0]].copy()
        frame["RET5"] = float("nan")
        frame["REL_VOL20"] = float("nan")
        frame["REL_TURN20"] = float("nan")
        frame["BREAK20"] = float("nan")
        frame["RET20"] = float("nan")
        results = build_discovery_ensemble(frame, record)
        self.assertEqual(results, [])
