import test from "node:test";
import assert from "node:assert/strict";
import { getNseCashMarketState } from "./nse_market_session.js";

test("NSE cash session is closed on a Sunday even during regular hours", () => {
  const state = getNseCashMarketState(new Date("2026-12-20T06:00:00.000Z"));
  assert.equal(state.localDate, "2026-12-20");
  assert.equal(state.status, "market_closed");
  assert.equal(state.isOpen, false);
});

test("NSE cash session is open on a normal weekday during regular hours", () => {
  const state = getNseCashMarketState(new Date("2026-12-21T05:30:00.000Z"));
  assert.equal(state.localDate, "2026-12-21");
  assert.equal(state.status, "market_open");
  assert.equal(state.isOpen, true);
});

test("NSE cash session is closed before regular open and on holidays", () => {
  assert.equal(getNseCashMarketState(new Date("2026-12-21T03:30:00.000Z")).isOpen, false);
  assert.equal(getNseCashMarketState(new Date("2026-12-25T06:00:00.000Z")).status, "market_closed");
});

test("NSE market state fails closed when the holiday calendar is out of date", () => {
  const state = getNseCashMarketState(new Date("2027-01-04T05:30:00.000Z"));
  assert.equal(state.status, "calendar_unavailable");
  assert.equal(state.isOpen, false);
});
