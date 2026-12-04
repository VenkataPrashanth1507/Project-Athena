import test from "node:test";
import assert from "node:assert/strict";
import { fetchCmMarketSnapshot, fetchCmWatchlistQuotes, CM_MARKET_PREFIXES, parseMcpPayload } from "./cm_market.js";

function result(payload) {
  return { content: [{ type: "text", text: JSON.stringify(payload) }] };
}

test("CM Market ingestion scans every supported symbol prefix and reports incomplete coverage", async () => {
  const calls = [];
  const client = {
    async callTool({ name, arguments: args }) {
      calls.push({ name, args });
      if (name === "cm_get_data_status") return result({ indices: { gainers: { available: true } } });
      if (name === "cm_get_allstocks_status") return result({
        available: true, segmentCounts: { EQUITY: 3157, TOTAL: 10299 },
      });
      if (name === "cm_get_live_indices") return result({ indices: { broad: [{ indexName: "NIFTY 50", last: 25000 }] } });
      if (name === "nse_get_market_movers") return result({ gainers: [{ symbol: "ABC" }], losers: [] });
      if (name === "cm_get_equity_stocks") {
        assert.equal(args.limit, 500);
        if (args.symbolFilter === "A") return result({
          segment: "EQUITY", returned: 1, updatedAt: "2026-12-01T10:00:00Z",
          stocks: [{ symbol: "ABC", series: "EQ", lastTradedPrice: 123.4, volume: 5000, value: 2.1 }],
        });
        return result({ segment: "EQUITY", returned: 0, stocks: [] });
      }
      throw new Error("Unexpected tool " + name);
    },
  };

  const snapshot = await fetchCmMarketSnapshot(client, new Date("2026-12-01T10:01:00Z"));
  assert.equal(snapshot.source, "NSE CM Market MCP");
  assert.equal(snapshot.universe.expectedCount, 3157);
  assert.equal(snapshot.universe.retrievedUniqueCount, 1);
  assert.equal(snapshot.universe.coverage, "partial");
  assert.equal(snapshot.stocks[0].symbol, "ABC");
  assert.equal(snapshot.stocks[0].turnoverValue, 2.1);
  assert.equal(snapshot.indices.length, 1);
  assert.equal(snapshot.indices[0].group, "broad");
  assert.equal(snapshot.movers.gainers.length, 1);
  assert.equal(calls.filter((x) => x.name === "cm_get_equity_stocks").length, CM_MARKET_PREFIXES.length);
  assert.equal(CM_MARKET_PREFIXES.length, 36);
});

test("watchlist quote path fails fast with a clear reason when upstream cache has never populated", async () => {
  const calls = [];
  const client = {
    async callTool({ name }) {
      calls.push(name);
      if (name === "cm_get_allstocks_status") {
        return result({ available: false, lastCrawled: "never", crawlIntervalMinutes: 1 });
      }
      throw new Error("Quote calls must not run while the upstream cache is unavailable");
    },
  };
  const snapshot = await fetchCmWatchlistQuotes(client, [{ symbol: "ABC", series: "EQ" }]);
  assert.equal(snapshot.status, "data_unavailable");
  assert.equal(snapshot.providerStatus, "upstream_cache_unavailable");
  assert.match(snapshot.unavailableReason, /lastCrawled: never/);
  assert.deepEqual(snapshot.stocks, []);
  assert.deepEqual(calls, ["cm_get_allstocks_status"]);
});

test("CM Market parser rejects malformed payloads", () => {
  assert.throws(() => parseMcpPayload({ content: [{ type: "text", text: "not-json" }] }), /invalid JSON/);
  assert.throws(() => parseMcpPayload({ isError: true }), /tool error/);
});


test("watchlist quote path requests only verified EQ candidates, not the full prefix universe", async () => {
  const calls = [];
  const client = {
    async callTool({ name, arguments: args }) {
      calls.push({ name, args });
      if (name === "cm_get_data_status") return result({ indices: { gainers: { available: true } } });
      if (name === "cm_get_allstocks_status") return result({ available: true, segmentCounts: { EQUITY: 3000 } });
      if (name === "cm_get_stock_quote") {
        if (args.symbol === "ABC") return result({
          symbol: "ABC", series: "EQ", lastTradedPrice: 123.4,
          openPrice: 120, highPrice: 125, lowPrice: 119,
          preClosePrice: 121, perChange: 1.98, volume: 10000,
          latestTimestamp: "2026-12-04T04:00:00Z",
        });
        throw new Error("quote unavailable");
      }
      throw new Error("Unexpected tool " + name);
    },
  };
  const candidates = [
    { symbol: "ABC", series: "EQ" },
    { symbol: "XYZ", series: "EQ" },
  ];
  const snapshot = await fetchCmWatchlistQuotes(client, candidates, new Date("2026-12-04T04:01:00Z"));
  assert.equal(snapshot.status, "connected");
  assert.equal(snapshot.stocks.length, 1);
  assert.equal(snapshot.stocks[0].symbol, "ABC");
  assert.equal(snapshot.stocks[0].ltp, 123.4);
  assert.equal(snapshot.stocks[0].series, "EQ");
  assert.equal(calls.filter((x) => x.name === "cm_get_stock_quote").length, 2);
  assert.equal(calls.some((x) => x.name === "cm_get_equity_stocks"), false);
});

test("watchlist quote path rejects symbol/series mismatches and marks no-quote result unavailable", async () => {
  const client = {
    async callTool({ name }) {
      if (name === "cm_get_data_status") return result({});
      if (name === "cm_get_allstocks_status") return result({ available: true });
      if (name === "cm_get_stock_quote") return result({
        symbol: "OTHER", series: "BE", lastTradedPrice: 88.5,
      });
      throw new Error("Unexpected tool " + name);
    },
  };
  const snapshot = await fetchCmWatchlistQuotes(client, [{ symbol: "ABC", series: "EQ" }]);
  assert.equal(snapshot.status, "data_unavailable");
  assert.equal(snapshot.stocks.length, 0);
});


test("full CM Market snapshot fails fast when provider caches are unpopulated", async () => {
  const calls = [];
  const client = {
    async callTool({ name }) {
      calls.push(name);
      if (name === "cm_get_data_status") return result({
        indices: {
          gainers: { available: false, lastCrawled: "never" },
          loosers: { available: false, lastCrawled: "never" },
        },
      });
      if (name === "cm_get_allstocks_status") return result({
        available: false,
        lastCrawled: "never",
      });
      if (name === "cm_get_live_indices") return result({
        error: "No live indices data available right now.",
      });
      if (name === "nse_get_market_movers" || name === "cm_get_equity_stocks") {
        throw new Error("This unavailable cache-backed tool should not be called");
      }
      throw new Error("Unexpected tool " + name);
    },
  };

  const snapshot = await fetchCmMarketSnapshot(client, new Date("2026-12-04T04:05:00Z"));
  assert.equal(snapshot.status, "data_unavailable");
  assert.equal(snapshot.providerStatus, "upstream_cache_unavailable");
  assert.match(snapshot.unavailableReason, /lastCrawled: never/);
  assert.match(snapshot.unavailableReason, /skipped all 36 equity-prefix requests/);
  assert.equal(snapshot.stocks.length, 0);
  assert.equal(snapshot.universe.prefixesQueried.length, 0);
  assert.equal(calls.filter((name) => name === "cm_get_equity_stocks").length, 0);
  assert.equal(calls.includes("nse_get_market_movers"), false);
});

test("CM Market snapshot reports connected only when at least one usable dataset exists", async () => {
  const client = {
    async callTool({ name }) {
      if (name === "cm_get_data_status") return result({
        indices: { gainers: { available: false }, loosers: { available: false } },
      });
      if (name === "cm_get_allstocks_status") return result({ available: false, lastCrawled: "never" });
      if (name === "cm_get_live_indices") return result({
        indices: { broad: [{ indexName: "NIFTY 50", last: 25000 }] },
      });
      throw new Error("Unexpected tool " + name);
    },
  };
  const snapshot = await fetchCmMarketSnapshot(client);
  assert.equal(snapshot.status, "connected");
  assert.equal(snapshot.providerStatus, "connected");
  assert.equal(snapshot.indices.length, 1);
  assert.equal(snapshot.stocks.length, 0);
});
