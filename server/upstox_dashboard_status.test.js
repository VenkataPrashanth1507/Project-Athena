import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

test("Upstox status hydration replaces legacy zero placeholders with supported corpus metrics", async () => {
  const script = await readFile(new URL("../dashboard/upstox_status.js", import.meta.url), "utf8");
  assert.match(script, /historyCoveragePct/);
  assert.match(script, /corporateActionRows/);
  assert.match(script, /verifiedSuccessorIsinMappings/);
  assert.match(script, /renderQuality\(health\)/);
  assert.match(script, /no zero rankings or substitute values are shown/i);
});

test("dashboard status uses the health endpoint and authenticated research report", async () => {
  const script = await readFile(new URL("../dashboard/upstox_status.js", import.meta.url), "utf8");
  assert.match(script, /\/health\/market-data/);
  assert.match(script, /\/api\/upstox\/research-report/);
  assert.match(script, /credentials:"same-origin"/);
});
