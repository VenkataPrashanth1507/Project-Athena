import test from "node:test";
import assert from "node:assert/strict";
import { mapMover } from "./normalizers.js";

test("mapMover admits only AMFI Small/Mid and excludes SME platform", () => {
  const universe = { ABC: "Small Cap", XYZ: "Mid Cap", BIG: "Large Cap" };
  const quote = mapMover(
    { symbol: "ABC", series: "EQ", ltp: "125.50", perChange: "4.2", trade_quantity: "1000", turnover: "250.0" },
    universe,
    "gainer",
    "2026-11-25T10:00:00+05:30",
  );
  assert.equal(quote.marketCapClass, "Small Cap");
  assert.equal(quote.last, 125.5);
  assert.equal(quote.changePct, 4.2);
  assert.equal(quote.turnoverCr, 2.5);
  assert.equal(mapMover({ symbol: "BIG", ltp: 100, perChange: 1 }, universe, "gainer", null), null);
  assert.equal(mapMover({ symbol: "ABC", series: "SM", ltp: 100, perChange: 1 }, universe, "gainer", null), null);
  assert.equal(mapMover({ symbol: "UNKNOWN", ltp: 100, perChange: 1 }, universe, "gainer", null), null);
});
