import test from "node:test";
import assert from "node:assert/strict";
import { fetchUpstoxWatchlistQuotes } from "./upstox_market.js";

const candidate = {
  symbol: "HUBTOWN",
  isin: "INE703H01016",
  series: "EQ",
  marketCapClass: "Small Cap",
};

test("Upstox quote source fails closed when the server token is missing", async () => {
  const result = await fetchUpstoxWatchlistQuotes([candidate], { env: {} });
  assert.equal(result.status, "data_unavailable");
  assert.equal(result.providerStatus, "credentials_missing");
  assert.match(result.unavailableReason, /UPSTOX_ACCESS_TOKEN/);
  assert.deepEqual(result.stocks, []);
});

test("Upstox V3 quote source requests the verified ISIN key and normalises a returned NSE EQ quote", async () => {
  let requestedUrl;
  let authorization;
  const now = new Date("2026-12-04T04:01:00.000Z");
  const result = await fetchUpstoxWatchlistQuotes([candidate], {
    env: { UPSTOX_ACCESS_TOKEN: "test-only-token" },
    now,
    fetchImpl: async (url, options) => {
      requestedUrl = new URL(url);
      authorization = options.headers.Authorization;
      return {
        ok: true,
        status: 200,
        async json() {
          return {
            status: "success",
            data: {
              "NSE_EQ:HUBTOWN": {
                instrument_token: "NSE_EQ|INE703H01016",
                symbol: "HUBTOWN",
                last_price: 246.5,
                prev_close_price: 244.0,
                net_change: 2.5,
                volume: 125000,
                timestamp: "2026-12-04T04:00:59.000Z",
                ohlc: { open: 245.0, high: 247.2, low: 244.5, close: 244.0, volume: 125000 },
              },
            },
          };
        },
      };
    },
  });

  assert.equal(requestedUrl.pathname, "/v3/market-quote/quotes");
  assert.equal(requestedUrl.searchParams.get("instrument_key"), "NSE_EQ|INE703H01016");
  assert.equal(authorization, "Bearer test-only-token");
  assert.equal(result.status, "connected");
  assert.equal(result.source, "Upstox Market Quote V3");
  assert.equal(result.stocks.length, 1);
  assert.equal(result.stocks[0].symbol, "HUBTOWN");
  assert.equal(result.stocks[0].series, "EQ");
  assert.equal(result.stocks[0].ltp, 246.5);
  assert.equal(result.stocks[0].changePct, 1.02459);
  assert.equal(result.stocks[0].high, 247.2);
  assert.equal(result.stocks[0].sourceTimestamp, "2026-12-04T04:00:59.000Z");
});

test("Upstox quote source does not label request receipt time as an exchange source timestamp", async () => {
  const result = await fetchUpstoxWatchlistQuotes([candidate], {
    env: { UPSTOX_ACCESS_TOKEN: "test-only-token" },
    now: new Date("2026-12-04T04:01:00.000Z"),
    fetchImpl: async () => ({
      ok: true,
      async json() {
        return {
          status: "success",
          data: {
            "NSE_EQ:HUBTOWN": {
              instrument_token: "NSE_EQ|INE703H01016",
              symbol: "HUBTOWN",
              last_price: 246.5,
              prev_close_price: 244.0,
              net_change: 2.5,
              volume: 125000,
              ohlc: { open: 245.0, high: 247.2, low: 244.5, close: 244.0, volume: 125000 },
            },
          },
        };
      },
    }),
  });
  assert.equal(result.status, "connected");
  assert.equal(result.stocks[0].sourceTimestamp, null);
  assert.equal(result.stocks[0].receivedAt, "2026-12-04T04:01:00.000Z");
  assert.equal(result.feedFreshness.quoteSourceTimestampCount, 0);
});

test("Upstox quote source rejects an instrument-key mismatch", async () => {
  const result = await fetchUpstoxWatchlistQuotes([candidate], {
    env: { UPSTOX_ACCESS_TOKEN: "test-only-token" },
    fetchImpl: async () => ({
      ok: true,
      async json() {
        return {
          status: "success",
          data: {
            "NSE_EQ:HUBTOWN": {
              instrument_token: "NSE_EQ|INE000A01000",
              symbol: "HUBTOWN",
              last_price: 246.5,
              prev_close_price: 244.0,
              ohlc: { open: 245, high: 247, low: 244, close: 244, volume: 100 },
            },
          },
        };
      },
    }),
  });
  assert.equal(result.status, "data_unavailable");
  assert.deepEqual(result.stocks, []);
  assert.deepEqual(result.missingSymbols, ["HUBTOWN"]);
});
