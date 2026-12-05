import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

test("theme toggle is included in the generated source and deployed dashboard", async () => {
  const [builder, html] = await Promise.all([
    readFile(new URL("../scripts/build_dashboard.py", import.meta.url), "utf8"),
    readFile(new URL("../dashboard/index.html", import.meta.url), "utf8"),
  ]);
  for (const source of [builder, html]) {
    assert.match(source, /id="themeToggle"/);
    assert.match(source, /theme\.js/);
    assert.match(source, /data-theme="light"/);
    assert.match(source, /--chart-bg/);
  }
});

test("theme controller restores, toggles and persists the selected theme", async () => {
  const source = await readFile(new URL("../dashboard/theme.js", import.meta.url), "utf8");
  const attributes = {};
  const handlers = {};
  const events = [];
  let stored = "light";
  const button = {
    textContent: "",
    setAttribute: (name, value) => { attributes[name] = value; },
    addEventListener: (name, handler) => { handlers[name] = handler; },
  };
  const root = {
    setAttribute: (name, value) => { attributes[name] = value; },
    getAttribute: (name) => attributes[name] || null,
  };
  const document = {
    documentElement: root,
    getElementById: () => button,
    createEvent: () => ({ initEvent: (name) => { events.push(name); } }),
    dispatchEvent: () => true,
  };
  const window = { localStorage: {
    getItem: () => stored,
    setItem: (key, value) => { stored = value; },
  } };
  vm.runInNewContext(source, { document, window });
  assert.equal(attributes["data-theme"], "light");
  assert.equal(button.textContent, "☾ Dark mode");
  handlers.click();
  assert.equal(attributes["data-theme"], "dark");
  assert.equal(stored, "dark");
  assert.ok(events.includes("athena-theme-change"));
});
