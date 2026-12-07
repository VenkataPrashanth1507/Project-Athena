import test from "node:test";
import assert from "node:assert/strict";
import {
  fetchUpstoxLiveSnapshot,
  selectUpstoxEligibleUniverse,
  UPSTOX_QUOTE_BATCH_SIZE,
} from "./upstox_market_data.js";

function mockResponse(data) {
  return { ok: true, async json() { return { status: "success", data }; } };
}
function candidate(symbol, isin, marketCapClass = "Small Cap", radarScore = 90) {
  return {
    symbol, isin, marketCapClass, series: "EQ", assetClass: "Equity",
    instrumentKey: "NSE_EQ|" + isin, radarScore,
  };
}
function quote(instrumentKey, overrides = {}) {
  return {
    instrument_token: instrumentKey,
    symbol: "ABC",
    last_price: 105,
    net_change: 5,
    volume: 10000,
    average_price: 103,
    timestamp: 1796376600000,
    last_trade_time: 1796376600000,
    ohlc: { open: 101, high: 106, low: 100, close: 100 },
    depth: {
      buy: [{ price: 104.9, quantity: 100 }, { price: 104.8, quantity: 200 }],
      sell: [{ price: 105.1, quantity: 150 }, { price: 105.2, quantity: 100 }],
    },
    ...overrides,
  };
}

test("candidate universe requires verified Small/Mid Cap, main-board EQ and matching valid ISIN", () => {
  const a = candidate("ABC", "INE123A01012", "Small Cap", 91);
  const rows = selectUpstoxEligibleUniverse([
    { ...a, symbol: "abc" },
    candidate("LARGE", "INE123B01011", "Large Cap"),
    { ...candidate("SME", "INE123C01010"), series: "SM" },
    { ...candidate("MISMATCH", "INE123D01019"), isin: "BAD" },
  ], {
    ABC: "Small Cap",
    LARGE: "Large Cap",
    SME: "Small Cap",
    MISMATCH: "Small Cap",
  }, {
    INE123A01012: "Small Cap",
    INE123B01011: "Large Cap",
    INE123C01010: "Small Cap",
  });
  assert.equal(rows.length, 1);
  assert.equal(rows[0].instrumentKey, "NSE_EQ|INE123A01012");
  assert.equal(rows[0].symbol, "ABC");
});

test("missing Analytics Token fails closed before making a network request", async () => {
  let calls = 0;
  await assert.rejects(fetchUpstoxLiveSnapshot({
    token: "",
    candidates: [candidate("ABC", "INE123A01012")],
    fetchImpl: async () => { calls += 1; throw new Error("must not call"); },
  }), /UPSTOX_ANALYTICS_TOKEN/);
  assert.equal(calls, 0);
});

test("quote request batches at 500 instruments and normalizes price, spread, depth and timestamp", async () => {
  const candidates = Array.from({ length: UPSTOX_QUOTE_BATCH_SIZE + 1 }, (_, i) => {
    const suffix = String(i).padStart(6, "0");
    return candidate("SYM" + suffix, "INE" + suffix + "A01", "Small Cap", 90);
  });
  const calls = [];
  const now = new Date(1796376600000 + 1000);
  const snapshot = await fetchUpstoxLiveSnapshot({
    token: "test-token",
    candidates,
    now,
    fetchImpl: async (url, options) => {
      calls.push({ url: String(url), options });
      const parsed = new URL(url);
      const keys = parsed.searchParams.get("instrument_key").split(",");
      const data = {};
      for (const key of keys) {
        data[key] = quote(key, {
          symbol: "UPSTOX_SYMBOL",
          last_trade_time: now.getTime() - 1000,
        });
      }
      return mockResponse(data);
    },
  });

  assert.equal(calls.length, 2);
  assert.equal(snapshot.status, "connected");
  assert.equal(snapshot.candidateCount, 501);
  assert.equal(snapshot.quotesReceived, 501);
  assert.equal(calls[0].options.headers.Authorization, "Bearer test-token");
  assert.equal(snapshot.quotes[0].last, 105);
  assert.equal(snapshot.quotes[0].previousClose, 100);
  assert.equal(snapshot.quotes[0].changePct, 5);
  assert.equal(snapshot.quotes[0].bestBid, 104.9);
  assert.equal(snapshot.quotes[0].bestAsk, 105.1);
  assert.ok(snapshot.quotes[0].spreadPct > 0);
  assert.equal(snapshot.quotes[0].bidDepthQty5, 300);
  assert.equal(snapshot.quotes[0].askDepthQty5, 250);
  assert.equal(snapshot.quotes[0].bidDepthValue5, 31450);
  assert.equal(snapshot.quotes[0].askDepthValue5, 26285);
  assert.equal(snapshot.quotes[0].bidLevels5.length, 2);
  assert.equal(snapshot.quotes[0].quoteFresh, true);
  assert.equal(snapshot.quotes[0].marketDataUsable, true);
});

test("future, missing or stale provider timestamps cannot pass market-data usability", async () => {
  const now = new Date(1796376600000);
  const rows = [
    candidate("ABC", "INE123A01012"),
    candidate("DEF", "INE123B01011"),
    candidate("GHI", "INE123C01010"),
  ];
  const overrides = [
    { timestamp: now.getTime() - 300000, last_trade_time: now.getTime() },
    { timestamp: null, last_trade_time: null },
    { timestamp: now.getTime() + 60000, last_trade_time: now.getTime() + 60000 },
  ];
  const snapshot = await fetchUpstoxLiveSnapshot({
    token: "test-token",
    candidates: rows,
    now,
    fetchImpl: async (url) => {
      const key = new URL(url).searchParams.get("instrument_key");
      const data = {};
      key.split(",").forEach((instrumentKey, i) => {
        data[instrumentKey] = quote(instrumentKey, overrides[i]);
      });
      return mockResponse(data);
    },
  });
  assert.equal(snapshot.status, "connected");
  assert.equal(snapshot.marketDataUsableCount, 0);
  assert.ok(snapshot.quotes.every((row) => row.marketDataUsable === false));
});

test("a failed batch is reported as partial and is not represented as a complete feed", async () => {
  const candidates = Array.from({ length: UPSTOX_QUOTE_BATCH_SIZE + 1 }, (_, i) => {
    const suffix = String(i).padStart(6, "0");
    return candidate("SYM" + suffix, "INE" + suffix + "A01");
  });
  let calls = 0;
  const now = new Date(1796376600000);
  const snapshot = await fetchUpstoxLiveSnapshot({
    token: "test-token",
    candidates,
    now,
    fetchImpl: async (url) => {
      calls += 1;
      if (calls === 2) return { ok: false, async json() { return { status: "error", message: "temporary failure" }; } };
      const key = new URL(url).searchParams.get("instrument_key").split(",")[0];
      return mockResponse({ [key]: quote(key, { last_trade_time: now.getTime() }) });
    },
  });
  assert.equal(snapshot.status, "partial");
  assert.equal(snapshot.connected, false);
  assert.equal(snapshot.failedBatches.length, 1);
});


test("response display keys do not replace the stable ISIN instrument token", async () => {
  const item = candidate("NHPC", "INE848E01016");
  const now = new Date(1796376600000);
  const snapshot = await fetchUpstoxLiveSnapshot({
    token: "test-token",
    candidates: [item],
    now,
    fetchImpl: async () => mockResponse({
      "NSE_EQ:NHPC": quote(item.instrumentKey, {
        symbol: "NHPC",
        last_trade_time: now.getTime(),
      }),
    }),
  });
  assert.equal(snapshot.status, "connected");
  assert.equal(snapshot.quotesReceived, 1);
  assert.equal(snapshot.quotes[0].instrumentKey, item.instrumentKey);
  assert.equal(snapshot.quotes[0].symbol, "NHPC");
  assert.equal(snapshot.marketDataUsableCount, 1);
});


test("fresh quote book with an old last trade remains non-usable", async () => {
  const item = candidate("ABC", "INE123A01012");
  const now = new Date(1796376600000);
  const snapshot = await fetchUpstoxLiveSnapshot({
    token: "test-token",
    candidates: [item],
    now,
    fetchImpl: async () => mockResponse({
      "NSE_EQ:ABC": quote(item.instrumentKey, {
        timestamp: now.getTime(),
        last_trade_time: now.getTime() - 300000,
      }),
    }),
  });
  assert.equal(snapshot.quotes[0].quoteFresh, true);
  assert.equal(snapshot.quotes[0].lastTradeFresh, false);
  assert.equal(snapshot.quotes[0].marketDataUsable, false);
  assert.equal(snapshot.quotes[0].marketDataStatus, "last_trade_stale_or_timestamp_missing");
});

test("provider cannot inject an unexpected instrument token into a requested ISIN slot", async () => {
  const item = candidate("ABC", "INE123A01012");
  const snapshot = await fetchUpstoxLiveSnapshot({
    token: "test-token",
    candidates: [item],
    now: new Date(1796376600000),
    fetchImpl: async () => mockResponse({
      [item.instrumentKey]: quote("NSE_EQ|INE999Z01011"),
    }),
  });
  assert.equal(snapshot.quotesReceived, 0);
  assert.equal(snapshot.status, "data_unavailable");
});
