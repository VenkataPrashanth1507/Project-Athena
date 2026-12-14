import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const serverSource = await readFile(new URL("./index.js", import.meta.url), "utf8");
const renderSource = await readFile(new URL("../render.yaml", import.meta.url), "utf8");

test("active server has no broker imports, credentials, caches or endpoints", () => {
  assert.doesNotMatch(serverSource, /upstox|UPSTOX/i);
});

test("Render blueprint does not request a retired broker credential", () => {
  assert.doesNotMatch(renderSource, /UPSTOX_ANALYTICS_TOKEN/i);
});

test("NSE historical candle route stays active in the server", () => {
  assert.match(serverSource, /\/api\/nse\/daily-history/);
  assert.match(serverSource, /NSE Bhavcopy/);
});
