import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

test("Upstox monitor defines the refresh handler before registering refresh controls", async () => {
  const script = await readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8");
  assert.match(script, /async function refresh\(\)/);
  assert.match(script, /fetch\("\/api\/live\/free-research\?limit=10/);
  assert.match(script, /document\.getElementById\("lp-refresh"\)\.addEventListener\("click", refresh\)/);
  assert.match(script, /window\.setInterval\(function \(\) \{[\s\S]*?refresh\(\);[\s\S]*?\}, 10_000\)/);
  assert.match(script, /if \(section\.classList\.contains\("active"\)\) refresh\(\)/);
});

test("Upstox monitor renders structured unavailable responses instead of remaining CONNECTING", async () => {
  const script = await readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8");
  assert.match(script, /response\.json\(\)\.catch\(function \(\) \{ return null; \}\)/);
  assert.match(script, /renderKpis\(data\);[\s\S]*?renderRows\(data\);[\s\S]*?renderFreshness\(data\)/);
  assert.match(script, /updateMonitorNotice\(data, response\.status\)/);
  assert.match(script, /data\.unavailableReason/);
  assert.match(script, /statusText\.textContent = "CONNECTION FAILED"/);
  assert.match(script, /id="lp-notice"[^']*hidden/);
});

test("Upstox daily chart quote badge has a defined updater", async () => {
  const script = await readFile(new URL("../dashboard/live_platform.js", import.meta.url), "utf8");
  assert.match(script, /function updateChartQuote\(data\)/);
  assert.match(script, /if \(!intraday\) updateChartQuote\(state\.lastResearchData\)/);
  assert.match(script, /Upstox quote · unavailable/);
});
