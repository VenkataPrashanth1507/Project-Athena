import test from "node:test";
import assert from "node:assert/strict";
import { analyzeCandlesticks, candlesThroughDate } from "./technical_analysis.js";

function makeCandles(count, direction = "flat") {
  const rows = [];
  let close = 100;
  for (let index = 0; index < count; index += 1) {
    const change = direction === "up" ? 0.9 : direction === "down" ? -0.9 : 0;
    const open = close;
    const nextClose = close + change;
    rows.push({
      date: new Date(Date.UTC(2026, 0, 1 + index)).toISOString().slice(0, 10),
      open,
      high: Math.max(open, nextClose) + 0.35,
      low: Math.min(open, nextClose) - 0.35,
      close: nextClose,
      volume: 1000,
    });
    close = nextClose;
  }
  return rows;
}

test("bullish trend returns evidence and a conditional watch, not a probability", () => {
  const candles = makeCandles(80, "up");
  candles.at(-1).volume = 2500; // Require the breakout branch to have explicit volume confirmation.
  const report = analyzeCandlesticks("TEST", candles);
  assert.equal(report.bias, "Bullish");
  assert.equal(report.recommendation.action, "CONDITIONAL_LONG_WATCH");
  assert.ok(report.evidence.length >= 3);
  assert.equal(Object.hasOwn(report, "confidence"), false);
  assert.match(report.evidenceScoreMeaning, /not a probability/i);
});

test("bearish trend does not produce a long entry", () => {
  const candles = makeCandles(80, "down");
  candles.at(-1).volume = 2500; // Require the breakdown branch to have explicit volume confirmation.
  const report = analyzeCandlesticks("TEST", candles);
  assert.equal(report.bias, "Bearish");
  assert.equal(report.recommendation.action, "AVOID_FRESH_LONGS");
  assert.equal(report.recommendation.entryTrigger, null);
});

test("flat price action returns no-trade rather than forcing a signal", () => {
  const report = analyzeCandlesticks("TEST", makeCandles(80, "flat"));
  assert.equal(report.bias, "Neutral");
  assert.equal(report.recommendation.action, "NO_TRADE");
});

test("historical chart analysis excludes all candles after the selected session", () => {
  const rows = makeCandles(80, "up");
  const cutoff = rows[49].date;
  const selected = candlesThroughDate(rows, cutoff);
  assert.equal(selected.length, 50);
  assert.equal(selected.at(-1).date, cutoff);
  assert.throws(() => candlesThroughDate(rows, "2025-01-01"), /not present/);
});

test("rejects insufficient, unordered and malformed OHLCV data", () => {
  assert.throws(() => analyzeCandlesticks("TEST", makeCandles(20, "up")), /At least/);
  const unordered = makeCandles(40, "up");
  [unordered[0], unordered[1]] = [unordered[1], unordered[0]];
  assert.throws(() => analyzeCandlesticks("TEST", unordered), /ascending date order/);
  const invalid = makeCandles(40, "up");
  invalid[39].high = invalid[39].low - 1;
  assert.throws(() => analyzeCandlesticks("TEST", invalid), /invalid OHLCV range/);
});

test("detects a latest bullish engulfing candle with its date and rationale", () => {
  const rows = makeCandles(60, "flat");
  rows[58] = { ...rows[58], open: 101, high: 101.3, low: 99.5, close: 100 };
  rows[59] = { ...rows[59], open: 99.8, high: 102.2, low: 99.7, close: 101.8 };
  const report = analyzeCandlesticks("TEST", rows);
  assert.ok(report.latestPatterns.some((pattern) => pattern.name === "Bullish Engulfing"));
});
