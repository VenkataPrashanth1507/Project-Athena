import test from "node:test";
import assert from "node:assert/strict";
import { normaliseUpstoxCandles, evaluateIntradayEntry, fetchIntradayEntrySnapshot } from "./intraday.js";

function sessionEpoch(minutesFromOpen) {
  return Date.UTC(2026, 11, 4, 3, 45) + minutesFromOpen * 60_000;
}
function validRawCandles(count = 25) {
  const rows = [];
  for (let i = 0; i < count; i++) {
    const close = i < 3 ? 100.3 : 100.85 + (i - 3) * 0.045;
    rows.push([sessionEpoch(i * 5) / 1000, close - 0.05, close + 0.12, close - 0.15, close, i === count - 1 ? 2400 : 1000]);
  }
  return rows;
}
const now = new Date("2026-12-04T06:00:00.000Z"); // 11:30 IST

test("normalises Upstox V3 array candles and discards an incomplete last candle", () => {
  const rows = validRawCandles(25);
  rows.push([sessionEpoch(27 * 5) / 1000, 102, 103, 101, 102.5, 3000]);
  const bars = normaliseUpstoxCandles({ status: "success", data: { candles: rows } }, { now });
  assert.equal(bars.length, 25);
  assert.equal(bars[0].intervalMinutes, 5);
  assert.equal(bars.at(-1).complete, true);
});

test("rejects malformed OHLC, duplicate timestamps and misaligned bars", () => {
  const badOhlc = validRawCandles(3);
  badOhlc[1] = [badOhlc[1][0], 100, 99, 98, 100.2, 1000];
  assert.throws(() => normaliseUpstoxCandles({ candles: badOhlc }, { now }), /OHLCV integrity/);
  const duplicate = validRawCandles(3);
  duplicate[2] = [...duplicate[1]];
  assert.throws(() => normaliseUpstoxCandles({ candles: duplicate }, { now }), /Duplicate/);
  const misaligned = validRawCandles(3);
  misaligned[1][0] += 60;
  assert.throws(() => normaliseUpstoxCandles({ candles: misaligned }, { now }), /aligned/);
});

test("entry engine confirms only the full five-part price-action rule set", () => {
  const bars = normaliseUpstoxCandles({ candles: validRawCandles(25) }, { now });
  const result = evaluateIntradayEntry(bars, { now });
  assert.equal(result.status, "confirmed_price_action_setup");
  assert.equal(result.entryConfirmation, true);
  assert.equal(result.paperTradeApproval, false);
  assert.equal(result.confirmationChecksTotal, 5);
  assert.ok(result.indicators.latestVolumeVsPrior20BarMedian >= 1.3);
});

test("entry engine fails closed on stale, sparse and out-of-session data", () => {
  const bars = normaliseUpstoxCandles({ candles: validRawCandles(25) }, { now });
  const sparse = bars.filter((_, index) => index !== bars.length - 2);
  assert.equal(evaluateIntradayEntry(sparse, { now }).status, "missing_session_candles");
  assert.equal(evaluateIntradayEntry(bars, { now: new Date("2026-12-04T07:00:00Z") }).status, "stale_candles");
  assert.equal(evaluateIntradayEntry(bars, { now: new Date("2026-12-04T10:30:00Z") }).status, "outside_cash_session");
});

test("entry engine rejects an earlier missing candle because session VWAP would be incomplete", () => {
  const bars = normaliseUpstoxCandles({ candles: validRawCandles(25) }, { now });
  const gap = bars.filter((_, index) => index !== 10);
  assert.equal(evaluateIntradayEntry(gap, { now }).status, "missing_session_candles");
});

test("NSE quote snapshots are never used as a candle fallback", async () => {
  const candidate = { symbol: "HUBTOWN", series: "EQ", isin: "INE703H01016", marketCapClass: "Small Cap" };
  const result = await fetchIntradayEntrySnapshot(candidate, { env: {}, now });
  assert.equal(result.status, "provider_not_configured");
  assert.equal(result.paperTradeApproval, false);
  assert.deepEqual(result.configurationRequired, ["ATHENA_INTRADAY_PROVIDER=upstox_v3", "UPSTOX_ACCESS_TOKEN"]);
});

test("Upstox request uses verified ISIN instrument key and keeps token server-side", async () => {
  const candidate = { symbol: "HUBTOWN", series: "EQ", isin: "INE703H01016", marketCapClass: "Small Cap" };
  let called;
  const result = await fetchIntradayEntrySnapshot(candidate, {
    env: { ATHENA_INTRADAY_PROVIDER: "upstox_v3", UPSTOX_ACCESS_TOKEN: "test-secret" }, now,
    fetchImpl: async (url, options) => {
      called = { url, options };
      return { ok: true, json: async () => ({ status: "success", data: { candles: validRawCandles(25) } }) };
    },
  });
  assert.match(called.url, /NSE_EQ%7CINE703H01016\/minutes\/5$/);
  assert.equal(called.options.headers.Authorization, "Bearer test-secret");
  assert.equal(result.symbol, "HUBTOWN");
  assert.equal(result.paperTradeApproval, false);
  assert.equal(JSON.stringify(result).includes("test-secret"), false);
});
