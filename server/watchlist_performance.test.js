import test from "node:test";
import assert from "node:assert/strict";
import { buildWatchlistPerformance, isAfterCashClose, isCashSessionOpen } from "./watchlist_performance.js";

function makeCandles(count = 70, direction = "up", endDate = "2026-12-04") {
  const rows = [];
  let close = 100;
  const end = new Date(endDate + "T00:00:00Z");
  for (let i = count - 1; i >= 0; i -= 1) {
    const date = new Date(end.getTime() - i * 86400000).toISOString().slice(0, 10);
    const change = direction === "up" ? 0.5 : direction === "down" ? -0.5 : 0.02;
    const open = close;
    const next = close + change;
    rows.push({date,sessionDate:date,timestamp:date+"T00:00:00.000Z",open,high:Math.max(open,next)+0.4,low:Math.min(open,next)-0.4,close:next,volume:1000});
    close = next;
  }
  return rows;
}
const instrument = {symbol:"TEST",series:"EQ",instrumentKey:"NSE_EQ|INE123456789",isin:"INE123456789"};

test("performance uses completed Upstox Historical Candle V3 daily OHLCV only", () => {
  const now = new Date("2026-12-07T04:30:00.000Z"); // Monday, 10:00 IST
  const candles = makeCandles(70,"up","2026-12-04");
  const latest = candles.at(-1);
  const previous = candles.at(-2);
  const result = buildWatchlistPerformance({ instrument, now, candles, quote: null });
  assert.equal(result.sessionDate,"2026-12-04"); // Current partial daily bar is excluded during cash session.
  assert.equal(result.quoteStatus,"not_returned");
  assert.equal(result.price,latest.close);
  assert.equal(result.priceSource,"Upstox Historical Candle V3 daily OHLCV");
  assert.equal(result.dailyChangePct,Number((((latest.close-previous.close)/previous.close)*100).toFixed(2)));
  assert.equal(result.intradayChangePct,Number((((latest.close-latest.open)/latest.open)*100).toFixed(2)));
  assert.equal(result.volume,latest.volume);
  assert.equal(result.volumeSource,"Upstox Historical Candle V3 completed daily candle");
  assert.match(result.volumeRatioBasis,/latest completed Upstox daily volume/i);
  assert.ok(result.technical);
  assert.ok(result.support !== null);
  assert.ok(result.resistance !== null);
});
test("performance falls back only to the last completed daily candle when quote timestamps are stale", () => {
  const now = new Date("2026-12-06T10:00:00.000Z"); // Sunday; latest finished session is Friday.
  const candles = makeCandles(70,"up","2026-12-04");
  const last = candles.at(-1), previous = candles.at(-2);
  const result = buildWatchlistPerformance({
    instrument, now, candles,
    quote:{symbol:"TEST",last:999,previousClose:100,open:100,changePct:899,volume:99999,quoteFresh:false,lastTradeFresh:false,marketDataStatus:"last_trade_stale_or_timestamp_missing"},
  });
  assert.equal(result.quoteStatus,"last_trade_stale_or_timestamp_missing");
  assert.equal(result.price,last.close);
  assert.equal(result.dailyChangePct,Number((((last.close-previous.close)/previous.close)*100).toFixed(2)));
  assert.equal(result.intradayChangePct,Number((((last.close-last.open)/last.open)*100).toFixed(2)));
  assert.equal(result.volume,last.volume);
  assert.equal(result.priceSource,"Upstox Historical Candle V3 daily OHLCV");
});

test("technical drivers include relevant volume, breakout and trend observations", () => {
  const candles = makeCandles(70,"up","2026-12-04");
  candles.at(-1).volume = 3000;
  const result = buildWatchlistPerformance({instrument,candles,now:new Date("2026-12-06T10:00:00.000Z")});
  assert.ok(result.possibleTechnicalDrivers.some((item)=>item.type==="volume"));
  assert.equal(result.technicalStatus,"available");
  assert.equal(typeof result.attributionWarning,"string");
});

test("cash-equity session clock uses India-local time and weekend gate", () => {
  assert.equal(isCashSessionOpen(new Date("2026-12-07T04:15:00.000Z")),true); // 09:45 Monday
  assert.equal(isCashSessionOpen(new Date("2026-12-07T10:15:00.000Z")),false); // 15:45 Monday
  assert.equal(isCashSessionOpen(new Date("2026-12-06T04:15:00.000Z")),false); // Sunday
  assert.equal(isAfterCashClose(new Date("2026-12-07T10:15:00.000Z")),true);
  assert.equal(isAfterCashClose(new Date("2026-12-07T09:00:00.000Z")),false);
  assert.equal(isAfterCashClose(new Date("2026-12-06T04:15:00.000Z")),true);
});

test("requires at least two verified completed candles", () => {
  assert.throws(() => buildWatchlistPerformance({instrument,candles:[]}),/At least two completed/);
});
