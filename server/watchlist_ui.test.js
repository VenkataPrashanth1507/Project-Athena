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

test("watchlist client refreshes selected intraday chart once per minute while visible", async () => {
  const script = await readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8");
  assert.match(script, /}, 60_000\)/);
  assert.match(script, /document\.visibilityState !== "visible"/);
  assert.match(script, /section\.classList\.contains\("active"\)/);
});

test("bookmark controls are decorated on dynamic Radar tables and stock suggestion cards", async () => {
  const script = await readFile(new URL("../dashboard/watchlist.js", import.meta.url), "utf8");
  assert.match(script, /table tbody tr/);
  assert.match(script, /suggestion-card/);
  assert.match(script, /MutationObserver/);
  assert.match(script, /aria-pressed/);
});
