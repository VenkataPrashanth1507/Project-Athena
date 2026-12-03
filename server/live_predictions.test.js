import test from "node:test";
import assert from "node:assert/strict";
import { selectLiveCandidates, buildLivePredictionSnapshot, buildFreeResearchSnapshot } from "./live_predictions.js";

const small = (overrides = {}) => ({
  symbol: "ABC", isin: "INE123A01016", series: "EQ", assetClass: "Equity",
  marketCapClass: "Small Cap", score: 80, liquidity: "Moderate", medianTurnover: 5,
  evidenceComponents: 4, ...overrides,
});

test("selects only mapped main-board EQ Small/Mid Cap securities", () => {
  const rows = [
    small(),
    small({ symbol: "LARGE", isin: "INE123A01024", marketCapClass: "Large Cap", score: 99 }),
    small({ symbol: "SME", isin: "INE123A01032", series: "SM", score: 98 }),
    small({ symbol: "WRONGMAP", isin: "INE123A01040", score: 97 }),
    small({ symbol: "MID", isin: "INE123A01057", marketCapClass: "Mid Cap", score: 85 }),
  ];
  const symbolMap = { ABC: "Small Cap", LARGE: "Large Cap", SME: "Small Cap", WRONGMAP: "Small Cap", MID: "Mid Cap" };
  const isinMap = {
    "INE123A01016": "Small Cap", "INE123A01024": "Large Cap",
    "INE123A01032": "Small Cap", "INE123A01040": "Large Cap", "INE123A01057": "Mid Cap",
  };
  const selected = selectLiveCandidates(rows, symbolMap, isinMap, 10);
  assert.deepEqual(selected.map((row) => row.symbol), ["MID", "ABC"]);
});

test("keeps discovery order by score and does not add liquidity as a bonus", () => {
  const selected = selectLiveCandidates([
    small({ symbol: "THIN", isin: "INE123A01016", liquidity: "Very thin", score: 91, medianTurnover: 0.01 }),
    small({ symbol: "LIQUID", isin: "INE123A01024", liquidity: "Moderate", score: 90, medianTurnover: 20 }),
  ], { THIN: "Small Cap", LIQUID: "Small Cap" }, {
    "INE123A01016": "Small Cap", "INE123A01024": "Small Cap",
  }, 10);
  assert.equal(selected[0].symbol, "THIN");
});

test("live snapshot labels confirmed, watch, no-trade and unavailable separately", async () => {
  const candidates = [
    { symbol: "A", isin: "INE123A01016", marketCapClass: "Small Cap", radarScore: 90, liquidity: "Moderate", medianTurnoverCr: 5 },
    { symbol: "B", isin: "INE123A01024", marketCapClass: "Small Cap", radarScore: 80, liquidity: "Thin", medianTurnoverCr: 1 },
    { symbol: "C", isin: "INE123A01032", marketCapClass: "Mid Cap", radarScore: 70, liquidity: "Moderate", medianTurnoverCr: 3 },
  ];
  const snapshots = {
    A: { status: "confirmed_price_action_setup", entryConfirmation: true, confirmationChecksPassed: 5,
      confirmationChecksTotal: 5, provider: "Upstox API v3", sourceTimestamp: "2026-12-04T04:00:00.000Z",
      indicators: { lastClose: 101 }, checks: [] },
    B: { status: "breakout_watch", confirmationChecksPassed: 3, provider: "Upstox API v3",
      providerTimestamp: "2026-12-04T04:00:00.000Z", indicators: {}, checks: [] },
    C: { status: "provider_credentials_missing", provider: "Upstox API v3" },
  };
  const result = await buildLivePredictionSnapshot({
    candidates, now: new Date("2026-12-04T04:01:00.000Z"),
    fetchSnapshot: async (candidate) => snapshots[candidate.symbol],
  });
  assert.equal(result.status, "connected");
  assert.equal(result.confirmedSetups, 1);
  assert.equal(result.breakoutWatches, 1);
  assert.deepEqual(result.rows.map((row) => row.signal), ["BULLISH_SETUP", "BREAKOUT_WATCH", "DATA_UNAVAILABLE"]);
  assert.ok(result.rows.every((row) => row.paperTradeApproval === false));
});

test("free NSE snapshot is display-only and never infers a signal", () => {
  const candidates = [
    { symbol: "ABC", isin: "INE123A01016", marketCapClass: "Small Cap", radarScore: 88, liquidity: "Thin" },
    { symbol: "XYZ", isin: "INE123A01024", marketCapClass: "Mid Cap", radarScore: 72, liquidity: "Moderate" },
  ];
  const result = buildFreeResearchSnapshot({
    candidates,
    stocks: [{ symbol: "ABC", series: "EQ", ltp: 123.4, open: 120, high: 125, low: 119,
      previousClose: 121, changePct: 1.98, volume: 10000, sourceTimestamp: "2026-12-03T10:00:00Z" }],
    radarSessionDate: "2026-12-02",
    receivedAt: "2026-12-03T10:02:00Z",
  });
  assert.equal(result.status, "connected");
  assert.equal(result.dataMode, "delayed_informational_snapshot");
  assert.equal(result.quotesReceived, 1);
  assert.equal(result.rows[0].ltp, 123.4);
  assert.equal(result.rows[1].ltp, null);
  assert.equal(result.rows[0].displayOnly, true);
  assert.equal(result.signalPolicy, "No live prediction or trade signal is generated from this NSE MCP data.");
  assert.equal(Object.hasOwn(result.rows[0], "signal"), false);
});


test("free NSE snapshot does not count zero or missing LTP as a received quote", () => {
  const candidates = [
    { symbol: "ZERO", isin: "INE123A01016", marketCapClass: "Small Cap", radarScore: 80, liquidity: "Thin" },
  ];
  const result = buildFreeResearchSnapshot({
    candidates,
    stocks: [{ symbol: "ZERO", series: "EQ", ltp: 0, sourceTimestamp: "2026-12-03T10:00:00Z" }],
    receivedAt: "2026-12-03T10:02:00Z",
  });
  assert.equal(result.status, "data_unavailable");
  assert.equal(result.quotesReceived, 0);
  assert.equal(result.rows[0].quoteAvailable, false);
  assert.equal(result.rows[0].ltp, 0);
});
