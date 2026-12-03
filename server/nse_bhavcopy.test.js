import test from "node:test";
import assert from "node:assert/strict";
import { fetchNseDailyHistory, normaliseNseDailyHistory } from "./nse_bhavcopy.js";

const validResult = {
  content: [{
    type: "text",
    text: JSON.stringify({
      symbol: "HUBTOWN",
      data: [
        { date: "2026-12-01", open: "240.00", high: "245.00", low: "239.00", close: "243.50", volume: "125000" },
        { date: "2026-12-02", open: "243.50", high: "247.00", low: "242.00", close: "246.00", volume: "130000" },
      ],
    }),
  }],
};

test("normalises NSE Bhavcopy daily OHLCV rows and sorts by date", () => {
  const result = normaliseNseDailyHistory({
    content: [{
      type: "text",
      text: JSON.stringify({
        rows: [
          { date: "03-12-2026", open: 246, high: 250, low: 244, close: 249, volume: 140000 },
          { date: "2026-12-02", open: 243.5, high: 247, low: 242, close: 246, volume: 130000 },
        ],
      }),
    }],
  }, { symbol: "HUBTOWN" });
  assert.equal(result.length, 2);
  assert.equal(result[0].date, "2026-12-02");
  assert.equal(result[1].date, "2026-12-03");
  assert.equal(result[1].interval, "1D");
  assert.equal(result[1].complete, true);
});

test("rejects malformed and invalid OHLCV rows without inventing values", () => {
  const result = normaliseNseDailyHistory({
    content: [{
      type: "text",
      text: JSON.stringify({
        data: [
          { date: "2026-12-01", open: 100, high: 99, low: 98, close: 100, volume: 1000 },
          { date: "2026-12-02", open: 100, high: 105, low: 99, close: null, volume: 1000 },
        ],
      }),
    }],
  }, { symbol: "ABC" });
  assert.deepEqual(result, []);
});

test("deduplicates repeated session dates", () => {
  const result = normaliseNseDailyHistory({
    content: [{
      type: "text",
      text: JSON.stringify({
        data: [
          { date: "2026-12-01", open: 100, high: 105, low: 99, close: 104, volume: 1000 },
          { date: "2026-12-01", open: 100, high: 105, low: 99, close: 104, volume: 1000 },
        ],
      }),
    }],
  }, { symbol: "ABC" });
  assert.equal(result.length, 1);
});

test("fetches daily history from the official NSE Bhavcopy MCP tool with no broker dependency", async () => {
  const calls = [];
  const response = await fetchNseDailyHistory("HUBTOWN", {
    now: new Date("2026-12-03T15:00:00.000Z"),
    client: {
      async callTool(args) {
        calls.push(args);
        return validResult;
      },
    },
  });
  assert.deepEqual(calls, [{ name: "get_stock_history", arguments: { symbol: "HUBTOWN" } }]);
  assert.equal(response.status, "connected");
  assert.equal(response.source, "NSE Bhavcopy MCP");
  assert.equal(response.timeframe, "1D");
  assert.equal(response.candleCount, 2);
  assert.equal(response.sourceTimestamp, "2026-12-02");
});

test("fails clearly when NSE Bhavcopy returns no valid daily OHLCV", async () => {
  await assert.rejects(
    () => fetchNseDailyHistory("HUBTOWN", {
      client: { async callTool() { return { content: [{ type: "text", text: JSON.stringify({ error: "No data" }) }] }; } },
    }),
    /No data/,
  );
});
