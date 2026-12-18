import test from "node:test";
import assert from "node:assert/strict";
import { currentPitMembership } from "./upstox_store.js";

test("currentPitMembership selects the latest valid AMFI interval", () => {
  const records = [
    { valid_from: "2024-07-05", valid_to: "2024-12-31", category: "Small Cap" },
    { valid_from: "2025-01-05", valid_to: "2025-06-30", category: "Mid Cap" },
    { valid_from: "2025-07-05", valid_to: "2025-12-31", category: "Large Cap" },
  ];
  assert.equal(currentPitMembership(records, "2025-03-15").category, "Mid Cap");
  assert.equal(currentPitMembership(records, "2025-08-15").category, "Large Cap");
});

test("currentPitMembership rejects expired or not-yet-valid classifications", () => {
  const records = [
    { valid_from: "2024-01-01", valid_to: "2024-12-31", category: "Small Cap" },
    { valid_from: "2026-07-05", valid_to: "2026-12-31", category: "Mid Cap" },
  ];
  assert.equal(currentPitMembership(records, "2025-02-01"), null);
  assert.equal(currentPitMembership(records, "2027-01-01"), null);
});

test("currentPitMembership fails closed on duplicate overlapping start dates", () => {
  const records = [
    { valid_from: "2026-07-05", valid_to: "2026-12-31", category: "Small Cap" },
    { valid_from: "2026-07-05", valid_to: "2026-12-31", category: "Mid Cap" },
  ];
  assert.throws(() => currentPitMembership(records, "2026-10-01"), /ambiguous/);
});
