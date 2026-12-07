import test from "node:test";
import assert from "node:assert/strict";
import {
  buildUpstoxObservation,
  evaluateTradeFilterCandidate,
  evaluateTradeFilterUniverse,
} from "./trade_filter.js";

const now = new Date("2026-12-07T04:00:00.000Z");
const candidate = {
  symbol: "ABC", series: "EQ", isin: "INE123A01016",
  marketCapClass: "Small Cap", assetClass: "Equity",
  identityVerified: true, score: 76, evidenceComponents: 4,
  medianTurnover: 8,
};
const quote = {
  timestamp: "2026-12-07T03:59:00.000Z",
  lastTradeTimestamp: "2026-12-07T03:59:00.000Z",
  receivedAt: "2026-12-07T04:00:00.000Z",
  marketDataUsable: true,
  last: 105, previousClose: 100, open: 101,
  bestBid: 104.9, bestAsk: 105.1, spreadPct: 0.19,
  lowerCircuitLimit: 84, upperCircuitLimit: 126,
  bidDepthValue5: 100000, askDepthValue5: 100000,
  bidLevels5: [{price:104.9,quantity:1000},{price:104.8,quantity:1000}],
  askLevels5: [{price:105.1,quantity:1000},{price:105.2,quantity:1000}],
};

function completeObservation() {
  return {
    source: "Upstox test feed", sourceAuthorised: true,
    sourceLicenseReference: "TEST-PERMISSION", asOf: now.toISOString(),
    lastTradeTimestamp: now.toISOString(), quoteUsable: true,
    referenceOrderSize: "INR 1000 notional", instrumentVerified: true,
    halted: false, restricted: false, spreadPct: 0.2,
    depthCoverageMultiple: 8, marketImpactPct: 0.1,
    priceBandHeadroomPct: 5, openingGapPct: 1,
    circuitLocked: false, surveillanceClear: true,
    corporateActionClear: true, stopDistancePct: 3, volatility20Pct: 1,
  };
}

test("a complete, fresh and explicitly authorised candidate can be conditionally paper eligible", () => {
  const row = evaluateTradeFilterCandidate(candidate, completeObservation(), now);
  assert.equal(row.paperTradeEligible, true);
  assert.equal(row.tradeabilityStatus, "conditional_paper_candidate");
  assert.ok(row.checks.every((item) => item.status === "pass"));
});

test("missing identity proof is unverified, not a pass", () => {
  const row = evaluateTradeFilterCandidate({...candidate, identityVerified: null}, completeObservation(), now);
  assert.equal(row.checks.find((item) => item.name === "NSE instrument identity").status, "unverified");
  assert.equal(row.paperTradeEligible, false);
});

test("a known BZ series failure remains fail even when observations are missing", () => {
  const row = evaluateTradeFilterCandidate({...candidate, series: "BZ"}, null, now);
  assert.equal(row.checks.find((item) => item.name === "Main-board common equity").status, "fail");
  assert.equal(row.checks.find((item) => item.name === "Bid/ask spread").status, "unverified");
});

test("unknown halt, restriction, circuit, surveillance and corporate actions remain unverified", () => {
  const observation = completeObservation();
  delete observation.halted;
  delete observation.restricted;
  delete observation.circuitLocked;
  delete observation.surveillanceClear;
  delete observation.corporateActionClear;
  const row = evaluateTradeFilterCandidate(candidate, observation, now);
  for (const name of ["Instrument status", "Circuit and surveillance", "Corporate actions"]) {
    assert.equal(row.checks.find((item) => item.name === name).status, "unverified");
  }
  assert.equal(row.paperTradeEligible, false);
});

test("stale, future or timezone-naive source timestamps cannot pass", () => {
  for (const timestamp of [
    "2026-12-07T03:40:00.000Z",
    "2026-12-07T04:01:00.000Z",
    "2026-12-07T03:59:00",
  ]) {
    const observation = {...completeObservation(), asOf: timestamp};
    const row = evaluateTradeFilterCandidate(candidate, observation, now);
    assert.notEqual(row.checks.find((item) => item.name === "Timestamped licensed observations").status, "pass");
  }
});

test("Upstox adapter derives quote-only observations but leaves unsupported exchange controls unknown", () => {
  const observation = buildUpstoxObservation(quote, {
    identityVerified: true, sourceRightsConfirmed: true, referenceOrderNotional: 1000,
  });
  assert.equal(observation.instrumentVerified, true);
  assert.equal(observation.quoteUsable, true);
  assert.ok(observation.depthCoverageMultiple >= 5);
  assert.ok(observation.marketImpactPct >= 0);
  assert.equal(observation.openingGapPct, 1);
  assert.equal(observation.priceBandHeadroomPct, 20);
  assert.equal(observation.circuitLocked, null);
  assert.equal(observation.surveillanceClear, null);
  assert.equal(observation.corporateActionClear, null);
  assert.equal(observation.halted, null);
});

test("missing reference notional or source acknowledgement does not invent pass values", () => {
  const observation = buildUpstoxObservation(quote, {identityVerified: true});
  assert.equal(observation.depthCoverageMultiple, null);
  assert.equal(observation.marketImpactPct, null);
  assert.equal(observation.sourceAuthorised, null);
  const row = evaluateTradeFilterCandidate(candidate, observation, now);
  assert.equal(row.checks.find((item) => item.name === "Reference order-size basis").status, "unverified");
  assert.equal(row.checks.find((item) => item.name === "Source authorisation").status, "unverified");
});

test("universe assessment preserves discoveries and keeps eligibility separate from score", () => {
  const report = evaluateTradeFilterUniverse([candidate, {...candidate,symbol:"DEF",identityVerified:false}], {
    "ABC:EQ": completeObservation(),
  }, now);
  assert.equal(report.candidateCount, 2);
  assert.equal(report.conditionalPaperEligible, 1);
  assert.equal(report.candidates.length, 2);
});
