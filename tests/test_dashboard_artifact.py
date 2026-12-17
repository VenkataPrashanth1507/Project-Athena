from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard"


class DashboardArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html_path = DASHBOARD / "index.html"
        cls.data_path = DASHBOARD / "dashboard_data.json"
        cls.app_path = DASHBOARD / "dashboard_app.js"
        cls.universe_path = DASHBOARD / "market_cap_universe.json"
        cls.isin_universe_path = DASHBOARD / "market_cap_isin_universe.json"
        if not cls.html_path.exists() or not cls.data_path.exists() or not cls.app_path.exists() or not cls.universe_path.exists() or not cls.isin_universe_path.exists():
            raise RuntimeError("Dashboard build must generate HTML, app JS, JSON data and ISIN universe before artifact tests")
        cls.html = cls.html_path.read_text(encoding="utf-8")
        cls.app_js = cls.app_path.read_text(encoding="utf-8")
        cls.payload = json.loads(cls.data_path.read_text(encoding="utf-8"))
        cls.market_cap_universe = json.loads(cls.universe_path.read_text(encoding="utf-8"))
        cls.market_cap_isin_universe = json.loads(cls.isin_universe_path.read_text(encoding="utf-8"))

    def test_dashboard_payload_is_valid_json_and_500_sessions(self):
        summary = self.payload["summary"]
        self.assertGreaterEqual(summary["sessions"], summary["target"])
        self.assertGreater(summary["rows"], 1_000_000)
        self.assertEqual(summary["duplicates"], 0)
        self.assertEqual(summary["badClose"], 0)
        self.assertEqual(summary["dateMismatch"], 0)

    def test_radar_search_dataset_contains_only_eligible_mainboard_small_mid_caps(self):
        summary = self.payload["summary"]
        self.assertEqual(len(self.payload["radar"]), summary["radarUniverseRows"])
        self.assertGreater(len(self.payload["radar"]), 1000)
        for row in self.payload["radar"]:
            self.assertIn(row["series"], {"EQ", "BZ"})
            self.assertRegex(row["isin"], r"^INE[A-Z0-9]{9}$")
            self.assertIn(row["marketCapClass"], {"Small Cap", "Mid Cap"})
            self.assertIn(row["assetClass"], {"Equity"})

    def test_dashboard_sections_and_filters_exist(self):
        for section in ("overview", "live", "stock-intelligence", "suggestions", "analysis", "radar", "activity", "backtest", "quality"):
            self.assertIn(f'id="{section}"', self.html)
        for control in (
            'id="search"', 'id="rs"', 'id="liq"', 'id="discovery"',
            'id="minscore"', 'id="minvol"', 'id="rset"', 'id="sortBy"',
            'id="sortOrder"', 'id="pageSize"', 'id="resetFilters"',
            'id="csvExport"', 'id="jsonExport"', 'id="radarCount"',
            'id="pager"', 'id="assetbars"', 'id="unknownbars"',
            'id="analysisRegime"', 'id="analysisKpis"', 'id="analysisMomentum"', 'id="analysisBreakouts"',
            'id="liveState"', 'id="liveTable"', 'id="refreshLive"', 'id="suggestionList"', 'id="suggestionNotice"',
            'id="assistantSuggestionStatus"', 'id="assistantSuggestionList"'
        ):
            self.assertIn(control, self.html)
        self.assertIn("Insufficient history", self.html)


    def test_stock_intelligence_groups_views_without_merging_their_engines(self):
        self.assertIn('<section class="section" id="stock-intelligence">', self.html)
        self.assertIn('id="stock-intelligence-tabs"', self.html)
        self.assertIn('id="stock-intelligence-panes"', self.html)
        for pane, tab in (
            ("suggestions", "si-tab-suggestions"),
            ("analysis", "si-tab-analysis"),
            ("radar", "si-tab-radar"),
            ("consensus", "si-tab-consensus"),
        ):
            self.assertRegex(self.html, rf'<section class="si-pane[^"]*" id="{pane}"')
            self.assertIn(f'data-si-tab="{pane}"', self.html)
            self.assertIn(f'id="{tab}"', self.html)
        self.assertIn('data-tab="stock-intelligence"', self.html)
        self.assertIn('data-si-tab="trade-filter"', self.html)
        self.assertIn('id="si-tab-trade-filter"', self.html)

        nav = self.html[self.html.index('<nav class="nav">'):self.html.index("</nav>", self.html.index('<nav class="nav">'))]
        for old_tab in ("suggestions", "analysis", "radar"):
            self.assertNotIn(f'data-tab="{old_tab}"', nav)
        self.assertIn("data-si-tab", self.html)

        trade_filter_js = (DASHBOARD / "trade_filter.js").read_text(encoding="utf-8")
        self.assertIn('getElementById("stock-intelligence-panes")', trade_filter_js)
        self.assertIn('getElementById("si-tab-trade-filter")', trade_filter_js)
        self.assertIn('section.className = "si-pane"', trade_filter_js)
        self.assertIn("panes.appendChild(section)", trade_filter_js)
        self.assertNotIn('createElement("button")', trade_filter_js)
        self.assertNotIn("nav.appendChild", trade_filter_js)
        self.assertNotIn('data-tab", "trade-filter"', trade_filter_js)
        self.assertIn("NSE-only", trade_filter_js)
        self.assertNotIn("Upstox", trade_filter_js)
        self.assertNotIn("/api/trade-filter/snapshot", trade_filter_js)

        self.assertIn("STOCK_INTELLIGENCE_PANES", self.app_js)
        self.assertIn("window.athenaSelectIntelligenceTab", self.app_js)
        self.assertIn('panes.querySelectorAll(".si-pane")', self.app_js)
        self.assertIn('x.setAttribute("aria-hidden",selected?"false":"true")', self.app_js)
        self.assertIn('selectStockIntelligencePane(x.getAttribute("data-si-tab"))', self.app_js)
        self.assertIn('data-si-tab', self.app_js)
        builder = (ROOT / "scripts" / "build_dashboard.py").read_text(encoding="utf-8")
        self.assertIn('id="stock-intelligence-tabs"', builder)
        self.assertIn('data-si-tab="radar"', builder)
        # The builder embeds APP_JS and overwrites dashboard_app.js on every build.
        # Guard the template itself so a checked-in runtime asset cannot mask a stale generator.
        self.assertIn('var STOCK_INTELLIGENCE_PANES', builder)
        self.assertIn('function selectStockIntelligencePane(id)', builder)
        self.assertIn('panes.querySelectorAll(".si-pane")', builder)

    def test_consensus_rankings_output_is_rank_only_and_corroborated(self):
        path = DASHBOARD / "consensus_rankings.json"
        self.assertTrue(path.exists(), "Consensus builder must publish dashboard/consensus_rankings.json")
        consensus = json.loads(path.read_text(encoding="utf-8"))
        # The EOD dashboard build can precede the separate shadow-ranking run.
        # Older consensus is permitted only because the UI labels the shadow lag.
        self.assertLessEqual(consensus["asOf"], self.payload["summary"]["latest"])
        self.assertEqual(consensus["status"], "available")
        self.assertEqual([x["name"] for x in consensus["availableRankers"]], ["V2", "V3", "Precision-first", "Liquidity-aware"])
        self.assertEqual(consensus["rankerCount"], 4)
        self.assertEqual(consensus["predictionStatus"]["predictedReturnsAvailable"], False)
        self.assertEqual(consensus["predictionStatus"]["calibratedProbabilitiesAvailable"], False)
        self.assertEqual(len(consensus["modelChallengers"]), 4)
        self.assertTrue(all(not x["rankAvailable"] for x in consensus["modelChallengers"]))
        rows = consensus["candidates"]
        self.assertTrue(rows)
        self.assertEqual([x["cumulativeRank"] for x in rows], list(range(1, len(rows) + 1)))
        self.assertTrue(all(x["modelSupport"] >= 2 for x in rows))
        self.assertTrue(all(x["series"] == "EQ" for x in rows))
        self.assertTrue(all(x["marketCapClass"] in {"Small Cap", "Mid Cap"} for x in rows))
        scores = [x["consensusScore"] for x in rows]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_trade_filter_overflow_is_contained_by_its_panel(self):
        self.assertIn(".shell{grid-template-columns:205px minmax(0,1fr)}", self.html)
        self.assertIn("main{min-width:0;", self.html)
        self.assertIn("#tf-table{display:block;width:100%;max-width:100%;min-width:0;overflow-x:auto", self.html)
        self.assertIn("#tf-table th,#tf-table td{white-space:normal;overflow-wrap:anywhere", self.html)
        self.assertIn('data-si-tab="consensus"', self.html)
        self.assertIn('id="consensus-table"', self.html)
        self.assertIn('src="consensus_rankings.js" defer', self.html)
        self.assertIn("meanRank", (DASHBOARD / "consensus_rankings.js").read_text(encoding="utf-8"))

    def test_ci_artifact_includes_all_dashboard_runtime_assets(self):
        workflow = (ROOT / ".github" / "workflows" / "athena-nse-only-refresh.yml").read_text(encoding="utf-8")
        artifact_block = workflow.split("path: |", 1)[1].split("\n      - name: Persist", 1)[0]
        self.assertIn("dashboard/", artifact_block)
        for asset in ("dashboard_app.js", "trade_filter.js", "theme.js", "consensus_rankings.js", "model_performance.js", "watchlist.js"):
            self.assertTrue((DASHBOARD / asset).is_file(), asset)

    def test_market_analysis_is_grounded_and_watchlists_follow_the_rules(self):
        analysis = self.payload["analysis"]
        self.assertEqual(analysis["asOf"], self.payload["summary"]["latest"])
        self.assertIn(analysis["regime"], {
            "Insufficient breadth history", "Broad positive participation",
            "Broad negative participation", "Positive but selective",
            "Weak participation", "Mixed participation"
        })
        self.assertTrue(analysis["observations"])
        for key in ("advancingPct", "positive5dPct", "positive20dPct"):
            value = analysis["breadth"][key]
            if value is not None:
                self.assertGreaterEqual(value, 0)
                self.assertLessEqual(value, 100)
        self.assertLessEqual(len(analysis["momentumWatch"]), 15)
        self.assertLessEqual(len(analysis["breakoutWatch"]), 15)
        for row in analysis["momentumWatch"]:
            self.assertGreater(row["ret1"], 0)
            self.assertGreater(row["ret5"], 0)
            self.assertGreaterEqual(row["relVol"], 1.5)
            self.assertGreaterEqual(row["score"], 60)
            self.assertGreaterEqual(row["medianTurnover"], 0.25)
        for row in analysis["breakoutWatch"]:
            self.assertTrue(row["breakout"])
            self.assertGreaterEqual(row["relVol"], 1.5)
            self.assertGreaterEqual(row["medianTurnover"], 0.25)


    def test_market_cap_universe_contains_only_official_categories(self):
        market_cap = self.payload["marketCap"]
        self.assertEqual(market_cap["status"], "available", market_cap.get("message"))
        self.assertGreater(len(self.market_cap_universe), 1000)
        self.assertGreater(market_cap.get("mappedSymbols", 0), 1000)
        self.assertEqual(market_cap.get("isinMappingStatus"), "available")
        self.assertGreater(len(self.market_cap_isin_universe), 1000)
        self.assertTrue(set(self.market_cap_isin_universe.values()).issubset({"Small Cap", "Mid Cap", "Large Cap"}))
        self.assertTrue(set(self.market_cap_universe.values()).issubset({"Small Cap", "Mid Cap", "Large Cap"}))
        for row in self.payload["suggestions"]:
            self.assertEqual(self.market_cap_universe[row["symbol"]], row["marketCapClass"])

    def test_retired_provider_suggestions_are_not_republished(self):
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        from build_dashboard import load_assistant_suggestions

        with tempfile.TemporaryDirectory() as temp:
            with patch("build_dashboard.DATA", Path(temp) / "data"):
                suggestions = load_assistant_suggestions({})
        self.assertEqual(suggestions["status"], "not_available")
        self.assertEqual(suggestions["candidates"], [])
        self.assertEqual(suggestions["researchCandidates"], [])
        self.assertNotIn("upstox", json.dumps(suggestions).lower())

    def test_suggestions_are_amfi_gated_and_exclude_large_caps(self):
        market_cap = self.payload["marketCap"]
        self.assertIn(market_cap["status"], {"available", "unavailable"})
        for row in self.payload["suggestions"]:
            self.assertIn(row["marketCapClass"], {"Small Cap", "Mid Cap"})
            self.assertIn(row["series"], {"EQ", "BZ"})
            self.assertTrue(row["signalTypes"])
            self.assertTrue(row["rationale"])
            self.assertIn(row["candidateTier"], {"Tier 1 · Exceptional", "Tier 2 · Speculative", "Tier 3 · Radar only"})
            self.assertIsInstance(row["paperTradeEligible"], bool)
            self.assertTrue(row["requiredControls"])

    def test_radar_scores_are_bounded(self):
        scores = [r["score"] for r in self.payload["radar"] if r["score"] is not None]
        self.assertTrue(scores)
        self.assertGreaterEqual(min(scores), 0)
        self.assertLessEqual(max(scores), 100)

    def test_radar_record_preserves_ohlc_and_lagged_volatility(self):
        import sys
        from types import SimpleNamespace
        sys.path.insert(0, str(ROOT / "scripts"))
        from build_dashboard import record

        row = SimpleNamespace(
            SYMBOL="TEST", SERIES="EQ", ISIN="INE000A01011",
            SERIES_GROUP="Mainboard equity", ASSET_CLASS="Equity",
            MARKET_CAP_CLASS="Small Cap", OPEN_PRICE=10.0, HIGH_PRICE=12.0,
            LOW_PRICE=9.0, CLOSE_PRICE=11.0, VOLATILITY20=0.025,
            RET1=0.01, RET5=0.03, RET20=0.08, RET60=0.12, RET120=None,
            TTL_TRD_QNTY=10000, TURNOVER_CR=1.25, REL_VOL20=2.2,
            REL_TURN20=1.8, DELIV_PER=35.0, DELIV_PREMIUM=1.1,
            BREAK20=True, LIQUIDITY_BAND="Moderate", LIQUIDITY_MED20_CR=1.0,
            RADAR_SCORE=85.0, EVIDENCE_LABEL="Broad evidence",
            EVIDENCE_COMPONENTS=6, DISCOVERY_CLASS="Broader equity universe",
            FWD1=None, FWD5=None, FWD10=None,
        )
        result = record(row)
        self.assertEqual(result["open"], 10.0)
        self.assertEqual(result["high"], 12.0)
        self.assertEqual(result["low"], 9.0)
        self.assertEqual(result["close"], 11.0)
        self.assertEqual(result["volatility20"], 0.025)

    def test_json_is_a_real_data_export_not_application_source(self):
        self.assertEqual(set(self.payload.keys()), {
            "summary", "daily", "radar", "gainers", "volume",
            "turnoverLeaders", "backtest", "liquidity", "method", "analysis", "suggestions", "marketCap", "assistantSuggestions", "tradeFilter"
        })
        self.assertEqual(len(self.payload["daily"]), self.payload["summary"]["sessions"])
        self.assertTrue(self.payload["summary"]["radarUniverseRows"] > 1000)
        self.assertIn("assetClass", self.payload["radar"][0])
        self.assertGreater(self.data_path.stat().st_size, 1_000_000)
        self.assertNotIn("function renderRadar", self.data_path.read_text(encoding="utf-8"))

    def test_dashboard_code_is_separate_and_linked(self):
        self.assertIn('src="dashboard_app.js" defer', self.html)
        self.assertIn("function renderRadar", self.app_js)
        self.assertTrue((DASHBOARD / "trade_filter.js").exists())
        self.assertIn('src="trade_filter.js" defer', self.html)
        self.assertIn("showModal()", self.app_js)
        self.assertIn("JSON.stringify(exportData", self.app_js)
        self.assertGreater(len(self.app_js), 5_000)

    def test_radar_filters_sorting_pagination_and_exports_are_present(self):
        for feature in (
            "discovery", "sortBy", "sortOrder", "pageSize",
            "prevPage", "nextPage", "athenaFilteredRadar",
            "athena_radar_", "filtered.json", "/api/live/free-research?limit=15", "Upstox Full Market Quotes V3",
            "setInterval(refreshLive", "renderSuggestions", "renderAssistantSuggestions"
        ):
            self.assertIn(feature, self.app_js)

    def test_trade_filter_javascript_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        result = subprocess.run([node, "--check", str(DASHBOARD / "trade_filter.js")], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_live_server_javascript_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        server_path = ROOT / "server" / "index.js"
        result = subprocess.run([node, "--check", str(server_path)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_dashboard_javascript_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as f:
            f.write(self.app_js)
            path = f.name
        try:
            result = subprocess.run([node, "--check", path], capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        finally:
            Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
