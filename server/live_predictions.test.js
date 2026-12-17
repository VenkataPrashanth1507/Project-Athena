import test from "node:test";
import assert from "node:assert/strict";
import { selectLiveCandidates, selectForecastResearchCandidates, buildFreeResearchSnapshot, buildNativeFocusForecast, nextNseSession } from "./live_predictions.js";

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

test("private Upstox snapshot is display-only and never infers a signal", () => {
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
  assert.equal(result.dataMode, "private_upstox_live_snapshot");
  assert.equal(result.quotesReceived, 1);
  assert.equal(result.rows[0].ltp, 123.4);
  assert.equal(result.rows[1].ltp, null);
  assert.equal(result.rows[0].displayOnly, true);
  assert.match(result.signalPolicy, /Upstox quotes are private, display-only snapshots and never feed into forecast scoring/);
  assert.equal(Object.hasOwn(result.rows[0], "signal"), false);
});


test("private Upstox snapshot matches stable ISIN before a renamed symbol", () => {
  const candidates = [
    { symbol: "OLDNAME", isin: "INE123A01016", marketCapClass: "Small Cap", radarScore: 80 },
  ];
  const result = buildFreeResearchSnapshot({
    candidates,
    stocks: [{
      symbol: "NEWNAME", isin: "INE123A01016", series: "EQ",
      ltp: 123.4, previousClose: 121, changePct: 1.98,
      sourceTimestamp: "2026-12-17T04:00:00Z",
      lastTradeTime: "2026-12-17T04:00:00Z",
      quoteAgeSeconds: 2, lastTradeAgeSeconds: 2,
      depthAvailable: true, bestBid: 123.3, bestAsk: 123.4,
      spreadPct: 0.08, quoteFresh: true,
    }],
    receivedAt: "2026-12-17T04:00:02Z",
  });
  assert.equal(result.rows[0].symbol, "OLDNAME");
  assert.equal(result.rows[0].ltp, 123.4);
  assert.equal(result.rows[0].quoteFresh, true);
  assert.equal(result.rows[0].lastTradeAgeSeconds, 2);
  assert.equal(result.rows[0].bestBid, 123.3);
});

test("private Upstox snapshot does not count zero or missing LTP as a received quote", () => {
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


const forecastResearch = (overrides = {}) => ({
  rank: 1,
  symbol: "ABC",
  series: "EQ",
  isin: "INE123A01016",
  marketCapClass: "Small Cap",
  consensusScore: 96.25,
  scoreType: "Uncalibrated Reciprocal Rank Fusion consensus score; not a probability or expected return",
  confidence: "High",
  rankerSupport: 3,
  meanEngineRank: 2,
  engineRanks: { "Precision-first": 1, V2: 2, V3: 3 },
  evidenceFamilyCount: 3,
  evidenceFamilies: ["Breakout structure", "Participation", "Price trend"],
  candidateTier: "Tier 2 · Speculative",
  rationale: ["Three independent engines support the discovery."],
  riskFlags: [],
  entryStatus: "blocked_risk_review",
  entryConfirmed: false,
  entryReasons: ["Late extension requires review"],
  riskPenaltyPoints: 20,
  riskAdjustedResearchScore: 76.25,
  featureCompleteness: { available: 6, required: 8, missing: ["CLOSE_LOCATION", "VOL_NORM_MOM"] },
  tradeabilityStatus: "Research only · paper-trade eligibility not certified",
  ...overrides,
});

const nseCalendar = {
  coverageEnd: "2026-12-31",
  holidays: [{ date: "2026-11-08" }, { date: "2026-11-10" }, { date: "2026-12-25" }],
  specialSessions: [{ date: "2026-11-08" }],
};

test("next NSE session respects holidays and weekend Muhurat sessions", () => {
  assert.equal(nextNseSession("2026-11-06", nseCalendar), "2026-11-08");
  assert.equal(nextNseSession("2026-11-08", nseCalendar), "2026-11-09");
  assert.equal(nextNseSession("2026-12-24", nseCalendar), "2026-12-28");
});

test("native focus forecast requires schema-v2 focus data", () => {
  const result = buildNativeFocusForecast({
    focus: { asOf: "2026-12-07", candidates: [] },
    shadow: { status: "shadow_rankings_only", asOf: "2026-12-07" },
    calendar: nseCalendar,
    today: "2026-12-07",
  });
  assert.equal(result.status, "data_blocked");
  assert.match(result.reason, /obsolete schema/);
});

test("native focus forecast requires matching shadow date and a valid target session", () => {
  const focus = {
    schemaVersion: 2, focusContractVersion: 2, status: "shortlist_ready",
    asOf: "2026-12-07", generatedAt: "2026-12-07T14:00:00Z",
    discoveryStatus: "available", noResearchDiscoveries: false,
    candidates: [forecastResearch({ rank: 1 })],
  };
  const shadow = {
    status: "shadow_rankings_only", asOf: "2026-12-07",
    createdAt: "2026-12-07T14:00:00Z",
  };
  const result = buildNativeFocusForecast({ focus, shadow, calendar: nseCalendar, today: "2026-12-07" });
  assert.equal(result.status, "available");
  assert.equal(result.discoveryAsOf, "2026-12-07");
  assert.equal(result.targetSession, "2026-12-08");
  assert.equal(result.researchCandidates[0].symbol, "ABC");
  assert.equal(result.modelStatus, "blocked_untrained");
  assert.equal(result.noExecutableCandidates, true);
});

test("native focus rejects a focus/shadow date mismatch instead of using stale candidates", () => {
  const focus = {
    focusContractVersion: 2, discoveryStatus: "available", asOf: "2026-12-04", status: "shortlist_ready", candidates: [forecastResearch()],
  };
  const shadow = { status: "shadow_rankings_only", asOf: "2026-12-07" };
  const result = buildNativeFocusForecast({
    focus, shadow, calendar: nseCalendar, today: "2026-12-07",
  });
  assert.equal(result.status, "data_blocked");
  assert.match(result.reason, /does not match/);
});

test("native focus blocks stale session data and expired target sessions", () => {
  const focus = {
    focusContractVersion: 2, discoveryStatus: "available", asOf: "2026-11-20", status: "shortlist_ready", candidates: [forecastResearch()],
  };
  const shadow = { status: "shadow_rankings_only", asOf: "2026-11-20" };
  const stale = buildNativeFocusForecast({
    focus, shadow, calendar: nseCalendar, today: "2026-12-07",
  });
  assert.equal(stale.status, "stale_forecast");
  const sixCalendarDaysOld = buildNativeFocusForecast({
    focus: {
      focusContractVersion: 2, discoveryStatus: "available",
      asOf: "2026-12-08", status: "shortlist_ready",
      candidates: [forecastResearch()],
    },
    shadow: { status: "shadow_rankings_only", asOf: "2026-12-08" },
    calendar: nseCalendar,
    today: "2026-12-14",
  });
  assert.equal(sixCalendarDaysOld.status, "stale_forecast");
  const expiredTarget = buildNativeFocusForecast({
    focus: { ...focus, asOf: "2026-12-04" },
    shadow: { ...shadow, asOf: "2026-12-04" },
    calendar: nseCalendar,
    today: "2026-12-08",
  });
  assert.equal(expiredTarget.status, "stale_forecast");
});

test("Upstox Monitor candidates come from forecast research discoveries and retain forecast rank", () => {
  const rows = [
    forecastResearch({ rank: 2, symbol: "XYZ", isin: "INE123A01024", marketCapClass: "Mid Cap", consensusScore: 91 }),
    forecastResearch({ rank: 1 }),
    forecastResearch({ rank: 3, symbol: "LARGE", isin: "INE123A01032", marketCapClass: "Large Cap" }),
    forecastResearch({ rank: 4, symbol: "BADISIN", isin: "INE123A01040" }),
    forecastResearch({ rank: 5, symbol: "NON_EQ", isin: "INE123A01057", series: "BE" }),
  ];
  const selected = selectForecastResearchCandidates(rows,
    { ABC: "Small Cap", XYZ: "Mid Cap", LARGE: "Large Cap", BADISIN: "Small Cap", NON_EQ: "Small Cap" },
    {
      "INE123A01016": "Small Cap", "INE123A01024": "Mid Cap",
      "INE123A01032": "Large Cap", "INE123A01040": "Mid Cap",
      "INE123A01057": "Small Cap",
    },
    10);
  assert.deepEqual(selected.map((row) => row.symbol), ["ABC", "XYZ"]);
  assert.equal(selected[0].consensusScore, 96.25);
  assert.equal(selected[0].rankerSupport, 3);
  assert.equal(selected[0].confidence, "Not predictive");
  assert.equal(selected[0].rankerAgreement, "3/3 rankers");
  assert.equal(selected[0].entryStatus, "blocked_risk_review");
  assert.equal(selected[0].entryConfirmed, false);
  assert.equal(selected[0].riskPenaltyPoints, 20);
  assert.deepEqual(selected[0].featureCompleteness.missing, ["CLOSE_LOCATION", "VOL_NORM_MOM"]);
  assert.equal(selected[0].paperTradeEligible, false);
});

test("forecast research selector rejects missing mappings and never falls back to Radar rows", () => {
  const selected = selectForecastResearchCandidates(
    [forecastResearch()],
    { ABC: "Small Cap" },
    {},
    10,
  );
  assert.deepEqual(selected, []);
});

test("Upstox snapshot carries target-session forecast provenance and separates research from paper admission", () => {
  const candidates = selectForecastResearchCandidates(
    [forecastResearch()],
    { ABC: "Small Cap" },
    { "INE123A01016": "Small Cap" },
    10,
  );
  const result = buildFreeResearchSnapshot({
    candidates,
    stocks: [{
      symbol: "ABC", series: "EQ", ltp: 123.4, open: 120, high: 125, low: 119,
      previousClose: 121, changePct: 1.98, volume: 10000,
      sourceTimestamp: "2026-12-07T03:30:00Z",
    }],
    forecast: {
      forecastDate: "2026-12-07",
      targetSession: "2026-12-08",
      discoveryAsOf: "2026-12-04",
      batchId: "ATHENA-20261207-080040",
      publishedAt: "2026-12-07T08:00:40+05:30",
      discoveryStatus: "available",
      noResearchDiscoveries: false,
      noExecutableCandidates: true,
      paperTradeCandidateCount: 0,
      modelStatus: "blocked_untrained",
      tradeFilterStatus: "not_certified",
    },
    receivedAt: "2026-12-07T03:31:00Z",
  });
  assert.equal(result.status, "connected");
  assert.equal(result.candidateListType, "native_daily_research_focus");
  assert.equal(result.forecastDate, "2026-12-07");
  assert.equal(result.targetSession, "2026-12-08");
  assert.equal(result.discoveryAsOf, "2026-12-04");
  assert.equal(result.forecastBatchId, "ATHENA-20261207-080040");
  assert.equal(result.candidateCount, 1);
  assert.equal(result.paperTradeCandidateCount, 0);
  assert.equal(result.rows[0].consensusScore, 96.25);
  assert.equal(result.rows[0].entryStatus, "blocked_risk_review");
  assert.equal(result.rows[0].entryConfirmed, false);
  assert.equal(result.rows[0].riskAdjustedResearchScore, 76.25);
  assert.equal(result.rows[0].quoteAvailable, true);
  assert.equal(result.rows[0].paperTradeEligible, false);
  assert.equal(result.rows[0].displayOnly, true);
  assert.equal(Object.hasOwn(result.rows[0], "radarScore"), false);
});

test("a blocked forecast preserves unknown discovery state instead of claiming zero discoveries", () => {
  const result = buildFreeResearchSnapshot({
    candidates: [],
    stocks: [],
    forecast: {
      discoveryStatus: "data_blocked",
      noResearchDiscoveries: null,
      noExecutableCandidates: true,
    },
  });
  assert.equal(result.status, "data_unavailable");
  assert.equal(result.discoveryStatus, "data_blocked");
  assert.equal(result.noResearchDiscoveries, null);
  assert.equal(result.noExecutableCandidates, true);
});

test("an explicit no-discovery forecast produces an empty list rather than historical Radar substitutions", () => {
  const result = buildFreeResearchSnapshot({
    candidates: [],
    stocks: [],
    forecast: {
      forecastDate: "2026-12-07",
      targetSession: "2026-12-08",
      discoveryStatus: "no_discoveries",
      noResearchDiscoveries: true,
      noExecutableCandidates: true,
      paperTradeCandidateCount: 0,
    },
  });
  assert.equal(result.status, "no_candidates");
  assert.equal(result.candidateCount, 0);
  assert.deepEqual(result.rows, []);
});
