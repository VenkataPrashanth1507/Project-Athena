import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

test("watchlist UI uses the native NSE instrument and daily-history endpoints", async () => {
  const [script, installer, html] = await Promise.all([
    readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8"),
    readFile(new URL("../scripts/build_model_performance_view.py", import.meta.url), "utf8"),
    readFile(new URL("../dashboard/index.html", import.meta.url), "utf8"),
  ]);
  assert.match(script, /athena-watchlist-v1/);
  assert.match(script, /data-watchlist-add/);
  assert.match(script, /api\/nse\/instruments/);
  assert.match(script, /api\/nse\/daily-history/);
  assert.match(script, /NSE Bhavcopy daily history/);
  assert.doesNotMatch(script, /api\/upstox\//);
  assert.match(script, /AthenaCandlestickChart/);
  assert.match(installer, /data-tab="watchlist"/);
  assert.match(installer, /id="watchlist"/);
  assert.match(html, /data-tab="watchlist"/);
  assert.match(html, /id="watchlist"/);
  assert.match(html, /src="watchlist\.js"/);
});

test("main market chart is NSE daily OHLCV only and broker endpoints are disabled", async () => {
  const [chart, server] = await Promise.all([
    readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8"),
    readFile(new URL("./index.js", import.meta.url), "utf8"),
  ]);
  assert.match(chart, /value="1D" selected/);
  for (const interval of ["1m", "2m", "3m", "5m", "10m", "15m", "30m"]) {
    assert.doesNotMatch(chart, new RegExp('value="' + interval + '"'));
  }
  assert.match(chart, /api\/nse\/daily-history/);
  assert.match(chart, /NSE-only mode shows completed daily Bhavcopy candles/);
  assert.doesNotMatch(chart, /api\/upstox\//);
  assert.match(server, /url\\.pathname\\.startsWith\\("\\/api\\/internal\\/upstox\\/"\\)/);\n  assert.doesNotMatch(server, /url\\.pathname === "\\/api\\/upstox\\//);
  assert.match(server, /url\.pathname === "\/api\/nse\/daily-history"/);
});

test("watchlist refreshes daily performance while visible without intraday candle polling", async () => {
  const script = await readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8");
  assert.match(script, /}, 60_000\)/);
  assert.match(script, /document\.visibilityState !== "visible"/);
  assert.match(script, /section\.classList\.contains\("active"\)/);
  assert.match(script, /afterNseClose\(\)/);
  assert.match(script, /refreshPerformance\(\{manual:false,refreshDaily:true,includeNews:true\}\)/);
  assert.doesNotMatch(script, /timeframe\.value = "1m"/);
  assert.doesNotMatch(script, /api\/upstox\//);
  const livePlatform = await readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8");
  assert.match(livePlatform, /}, 10_000\)/);
  assert.doesNotMatch(livePlatform, /value="1m"/);
});

test("Watchlist search collapses after a stock is added and can be reopened", async () => {
  const script = await readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8");
  assert.match(script, /watchlist-search-toggle/);
  assert.match(script, /function setSearchCollapsed\(collapsed\)/);
  assert.match(script, /if \(addedFromSearch\) setSearchCollapsed\(true\)/);
  assert.match(script, /searchToggle\.addEventListener\("click"/);
  assert.match(script, /searchForm\.hidden = Boolean\(collapsed\)/);
});

test("Watchlist chart is locked to completed NSE daily candles", async () => {
  const [script, chart, html] = await Promise.all([
    readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8"),
    readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8"),
    readFile(new URL("../dashboard/index.html", import.meta.url), "utf8"),
  ]);
  assert.match(script, /timeframe\.value = "1D"/);
  assert.match(script, /timeframe\.disabled = true/);
  assert.match(script, /api\/nse\/daily-history/);
  assert.doesNotMatch(script, /timeframe\.value = "1m"/);
  assert.doesNotMatch(script, /timeframeManuallySelected|watchlist-minute-mode|api\/upstox\//);
  assert.match(html, /<option value="1D">1D · NSE Daily<\/option>/);
  assert.match(chart, /NSE-only mode shows completed daily Bhavcopy candles/);
  assert.doesNotMatch(chart, /value="1m"|value="2m"|value="3m"|value="5m"|value="10m"|value="15m"|value="30m"/);
});

test("bookmark controls are decorated on dynamic Radar tables and stock suggestion cards", async () => {
  const script = await readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8");
  assert.match(script, /table tbody tr/);
  assert.match(script, /suggestion-card/);
  assert.match(script, /MutationObserver/);
  assert.match(script, /aria-pressed/);
});

test("Watchlist shows no routine yellow notices and reserves the top alert band for errors", async () => {
  const [script, sync, html, installer] = await Promise.all([
    readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8"),
    readFile(new URL("../dashboard/watchlist_sync.js", import.meta.url), "utf8"),
    readFile(new URL("../dashboard/index.html", import.meta.url), "utf8"),
    readFile(new URL("../scripts/build_model_performance_view.py", import.meta.url), "utf8"),
  ]);
  const start = html.indexOf('<section class="section" id="watchlist">');
  const end = html.indexOf("</section>", start);
  const watchlistHtml = html.slice(start, end);
  assert.match(watchlistHtml, /id="watchlist-alert".*hidden/);
  assert.doesNotMatch(watchlistHtml, /class="notice"/);
  assert.doesNotMatch(watchlistHtml, /saved locally in this browser/i);
  assert.doesNotMatch(watchlistHtml, /watchlist-message/);
  assert.match(script, /getElementById\("watchlist-alert"\)/);
  assert.match(sync, /getElementById\("watchlist-alert"\)/);
  assert.doesNotMatch(script, /watchlist-message/);
  assert.doesNotMatch(sync, /watchlist-message/);
  assert.match(script, /node\.hidden = false/);
  assert.match(sync, /node\.hidden = false/);
  const templateStart = installer.indexOf('WATCHLIST_SECTION =');
  const templateEnd = installer.indexOf('def install_view');
  const watchlistTemplate = installer.slice(templateStart, templateEnd);
  assert.match(watchlistTemplate, /id="watchlist-alert"/);
  assert.doesNotMatch(watchlistTemplate, /class="notice"/);
});
