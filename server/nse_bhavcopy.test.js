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
  assert.throws(() => normaliseNseDailyHistory({
    content: [{
      type: "text",
      text: JSON.stringify({
        data: [
          { date: "2026-12-01", open: 100, high: 99, low: 98, close: 100, volume: 1000 },
          { date: "2026-12-02", open: 100, high: 105, low: 99, close: null, volume: 1000 },
        ],
      }),
    }],
  }, { symbol: "ABC" }), /no valid daily OHLCV/i);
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

test("checks NSE corporate actions before requesting three months of daily Bhavcopy history", async () => {
  const calls = [];
  const response = await fetchNseDailyHistory("HUBTOWN", {
    now: new Date("2026-12-03T15:00:00.000Z"),
    client: {
      async callTool(args) {
        calls.push(args);
        if (args.name === "get_corporate_actions") {
          return { content: [{ type: "text", text: JSON.stringify({ data: [] }) }] };
        }
        if (args.name === "get_stock_history") return validResult;
        throw new Error("Unexpected NSE Bhavcopy tool " + args.name);
      },
    },
  });
  assert.deepEqual(calls, [
    { name: "get_corporate_actions", arguments: { symbol: "HUBTOWN", fromDate: "2026-09-03", toDate: "2026-12-03" } },
    { name: "get_stock_history", arguments: { symbol: "HUBTOWN", months: 3, endDate: "today" } },
  ]);
  assert.equal(response.status, "connected");
  assert.equal(response.source, "NSE Bhavcopy MCP");
  assert.equal(response.timeframe, "1D");
  assert.equal(response.candleCount, 2);
  assert.equal(response.sourceTimestamp, "2026-12-02");
  assert.equal(response.corporateActionsStatus, "complete");
});

test("matches a large daily price discontinuity to its NSE bonus corporate action", async () => {
  const result = await fetchNseDailyHistory("ABC", {
    now: new Date("2026-12-03T15:00:00.000Z"),
    client: {
      async callTool(args) {
        if (args.name === "get_corporate_actions") {
          return { content: [{ type: "text", text: JSON.stringify({ data: [
            { exDate: "2026-12-02", actionType: "BONUS", purpose: "1:1 Bonus", adjustmentFactor: 0.5 },
          ] }) }] };
        }
        if (args.name === "get_stock_history") {
          return { content: [{ type: "text", text: JSON.stringify({ data: [
            { date: "2026-12-01", open: 198, high: 202, low: 197, close: 200, volume: 100000 },
            { date: "2026-12-02", open: 99, high: 102, low: 98, close: 100, volume: 150000 },
          ] }) }] };
        }
        throw new Error("Unexpected NSE Bhavcopy tool " + args.name);
      },
    },
  });
  assert.equal(result.corporateActionsStatus, "complete");
  assert.equal(result.corporateActionDiscontinuities.length, 1);
  assert.equal(result.corporateActionDiscontinuities[0].actionType, "BONUS");
  assert.equal(result.corporateActionDiscontinuities[0].changePct, -50);
  assert.equal(result.corporateActionDiscontinuities[0].adjustmentFactor, 0.5);
  assert.deepEqual(result.unexplainedPriceDiscontinuities, []);
});

test("preserves an NSE corporate-action completeness warning and nested event list", async () => {
  const result = await fetchNseDailyHistory("ABC", {
    now: new Date("2026-12-03T15:00:00.000Z"),
    client: {
      async callTool(args) {
        if (args.name === "get_corporate_actions") {
          return { content: [{ type: "text", text: JSON.stringify({
            warning: "Some event categories were not returned",
            data: { events: [
              { exDate: "2026-12-02", actionType: "DIVIDEND", purpose: "Interim dividend", adjustmentFactor: null },
            ] },
          }) }] };
        }
        if (args.name === "get_stock_history") return validResult;
        throw new Error("Unexpected NSE Bhavcopy tool " + args.name);
      },
    },
  });
  assert.equal(result.corporateActionsStatus, "incomplete");
  assert.match(result.corporateActionsWarning, /Some event categories/);
  assert.equal(result.corporateActions.length, 1);
  assert.equal(result.corporateActions[0].exDate, "2026-12-02");
});

test("keeps history visible but warns when NSE corporate-action lookup fails", async () => {
  const result = await fetchNseDailyHistory("HUBTOWN", {
    now: new Date("2026-12-03T15:00:00.000Z"),
    client: {
      async callTool(args) {
        if (args.name === "get_corporate_actions") {
          return { content: [{ type: "text", text: JSON.stringify({ error: "NSE corporate action service unavailable" }) }] };
        }
        if (args.name === "get_stock_history") return validResult;
        throw new Error("Unexpected NSE Bhavcopy tool " + args.name);
      },
    },
  });
  assert.equal(result.status, "connected");
  assert.equal(result.corporateActionsStatus, "unavailable");
  assert.match(result.corporateActionsWarning, /corporate action service unavailable/i);
  assert.ok(result.limitations.some((item) => /corporate-action history could not be fully verified/i.test(item)));
});

test("fails clearly when NSE Bhavcopy returns no valid daily OHLCV", async () => {
  await assert.rejects(
    () => fetchNseDailyHistory("HUBTOWN", {
      client: { async callTool() { return { content: [{ type: "text", text: JSON.stringify({ error: "No data" }) }] }; } },
    }),
    /No data/,
  );
});
