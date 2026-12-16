import test from "node:test";
import assert from "node:assert/strict";
import { access, readFile } from "node:fs/promises";

const dashboardUrl = new URL("../dashboard/index.html", import.meta.url);
const html = await readFile(dashboardUrl, "utf8");

test("every dashboard navigation tab has a matching section", () => {
  const tabs = [...html.matchAll(/data-tab="([^"]+)"/g)].map((match) => match[1]);
  const sections = new Set(
    [...html.matchAll(/<section\b[^>]*\bid="([^"]+)"/g)].map((match) => match[1]),
  );
  assert.ok(tabs.length > 0, "dashboard navigation should not be empty");
  for (const tab of tabs) {
    assert.ok(sections.has(tab), 'navigation tab "' + tab + '" has no matching section');
  }
});

test("all local dashboard script references resolve to tracked files", async () => {
  const scripts = [...html.matchAll(/<script\b[^>]*\bsrc=["']([^"']+)["'][^>]*>/g)]
    .map((match) => match[1])
    .filter((src) => !/^(https?:)?\/\//i.test(src));
  assert.ok(scripts.length > 0, "dashboard should load its application scripts");
  for (const src of scripts) {
    await access(new URL(src, dashboardUrl));
  }
});

test("dashboard build template preserves the modular workspace", async () => {
  const source = await readFile(new URL("../scripts/build_dashboard.py", import.meta.url), "utf8");
  for (const id of ["stock-intelligence", "watchlist", "system-control", "sc-app", "sc-market", "sc-research", "sc-trade", "sc-watchlist", "sc-runs"]) {
    assert.ok(source.includes('id="' + id + '"'), "build template missing " + id);
  }
  for (const script of ["trade_filter.js", "model_performance.js", "watchlist.js", "system_control.js"]) {
    assert.ok(source.includes(script), "build template missing script " + script);
  }
  assert.ok(!source.includes('(OUT/"dashboard_app.js").write_text(APP_JS'), "legacy dashboard client must not overwrite modular client");
});

test("Command Center is present and explicitly read-only", async () => {
  for (const id of ["system-control", "sc-app", "sc-market", "sc-research", "sc-trade", "sc-watchlist", "sc-runs"]) {
    assert.match(html, new RegExp("id=['\"]" + id + "['\"]"), "missing Command Center element: " + id);
  }
  assert.match(html, /does not start, stop or modify research pipelines/i);
  const control = await readFile(new URL("../dashboard/system_control.js", import.meta.url), "utf8");
  assert.match(control, /workflow_runs/);
  assert.doesNotMatch(control, /method\s*:\s*["'](?:POST|PUT|PATCH|DELETE)["']/i);
});
