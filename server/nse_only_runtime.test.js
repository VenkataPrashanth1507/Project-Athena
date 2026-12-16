import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const serverSource = await readFile(new URL("./index.js", import.meta.url), "utf8");
const storeSource = await readFile(new URL("./upstox_store.js", import.meta.url), "utf8");
const renderSource = await readFile(new URL("../render.yaml", import.meta.url), "utf8");

test("Upstox ingestion is server-side only and validates the Analytics Token", () => {
  assert.match(serverSource, /\/api\/internal\/upstox\//);
  assert.match(serverSource, /authorizeUpstoxIngestion/);
  assert.match(serverSource, /createHash\("sha256"\)/);
  assert.match(serverSource, /api\.upstox\.com\/v2\/fundamentals/);
  assert.match(storeSource, /athena_upstox_daily_candles/);
  assert.match(storeSource, /athena_upstox_corporate_actions/);
  assert.match(storeSource, /ON CONFLICT/);
  assert.doesNotMatch(serverSource, /UPSTOX_ANALYTICS_TOKEN\s*=/);
});

test("Upstox token is supplied to the private ingestion runner, not Render blueprint", () => {
  assert.doesNotMatch(renderSource, /UPSTOX_ANALYTICS_TOKEN/);
});

test("NSE historical candle route stays active for legacy comparison and research", () => {
  assert.match(serverSource, /\/api\/nse\/daily-history/);
  assert.match(serverSource, /NSE Bhavcopy/);
});
