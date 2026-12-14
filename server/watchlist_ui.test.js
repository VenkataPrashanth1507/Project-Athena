import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

test("watchlist UI includes persistent storage, bookmark actions, search and a separate chart", async () => {
  const [script, installer, html] = await Promise.all([
    readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8"),
    readFile(new URL("../scripts/build_model_performance_view.py", import.meta.url), "utf8"),
    readFile(new URL("../dashboard/index.html", import.meta.url), "utf8"),
  ]);
  assert.match(script, /athena-watchlist-v1/);
  assert.match(script, /data-watchlist-add/);
  assert.match(script, /api\/upstox\/instruments/);
  assert.match(script, /api\/upstox\/candles/);
  assert.match(script, /AthenaCandlestickChart/);
  assert.match(installer, /data-tab="watchlist"/);
  assert.match(installer, /id="watchlist"/);
  assert.match(html, /data-tab="watchlist"/);
  assert.match(html, /id="watchlist"/);
  assert.match(html, /src="watchlist\.js"/);
});

test("main market chart uses NSE daily history and disables broker intraday endpoints", async () => {
  const [chart, server] = await Promise.all([
    readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8"),
    readFile(new URL("./index.js", import.meta.url), "utf8"),
  ]);
  assert.match(chart, /api\/nse\/daily-history\?symbol=/);
  assert.match(chart, /var intraday = false/);
  assert.match(chart, /NSE BHAVCOPY · 1D/);
  assert.doesNotMatch(chart, /api\/upstox\/candles/);
  assert.match(server, /url\.pathname\.startsWith\("\/api\/upstox\/"\)/);
  assert.match(server, /url\.pathname === "\/api\/nse\/daily-history"/);
});

test("watchlist refreshes NSE daily chart and never requests intraday broker candles", async () => {
  const script = await readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8");
  assert.match(script, /}, 60_000\)/);
  assert.match(script, /document\.visibilityState !== "visible"/);
  assert.match(script, /section\.classList\.contains\("active"\)/);
  assert.match(script, /timeframe\.value = "1D"/);
  assert.match(script, /api\/nse\/daily-history/);
  assert.doesNotMatch(script, /api\/upstox/);
  const livePlatform = await readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8");
  assert.match(livePlatform, /var intraday = false/);
  assert.match(livePlatform, /api\/nse\/daily-history/);
  assert.doesNotMatch(livePlatform, /api\/upstox/);
});

test("Watchlist search collapses after a stock is added and can be reopened", async () => {
  const script = await readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8");
  assert.match(script, /watchlist-search-toggle/);
  assert.match(script, /function setSearchCollapsed\(collapsed\)/);
  assert.match(script, /if \(addedFromSearch\) setSearchCollapsed\(true\)/);
  assert.match(script, /searchToggle\.addEventListener\("click"/);
  assert.match(script, /searchForm\.hidden = Boolean\(collapsed\)/);
});

test("Watchlist is restricted to NSE daily candles in NSE-only mode", async () => {
  const script = await readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8");
  assert.match(script, /timeframe\.value = "1D"/);
  assert.match(script, /function setupMinuteModeControl\(\)/);
  assert.doesNotMatch(script, /timeframe\.value = "1m"/);
  assert.doesNotMatch(script, /watchlist-minute-mode/);
  const chart = await readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8");
  assert.match(chart, /NSE BHAVCOPY · 1D/);
  assert.doesNotMatch(chart, /Upstox/);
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
