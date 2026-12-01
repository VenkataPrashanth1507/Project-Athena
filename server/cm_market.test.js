import test from "node:test";
import assert from "node:assert/strict";
import { fetchCmMarketSnapshot, CM_MARKET_PREFIXES, parseMcpPayload } from "./cm_market.js";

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
  assert.equal(snapshot.indices.length, 1);\n  assert.equal(snapshot.indices[0].group, "broad");
  assert.equal(snapshot.movers.gainers.length, 1);
  assert.equal(calls.filter((x) => x.name === "cm_get_equity_stocks").length, CM_MARKET_PREFIXES.length);
  assert.equal(CM_MARKET_PREFIXES.length, 36);
});

test("CM Market parser rejects malformed payloads", () => {
  assert.throws(() => parseMcpPayload({ content: [{ type: "text", text: "not-json" }] }), /invalid JSON/);
  assert.throws(() => parseMcpPayload({ isError: true }), /tool error/);
});
