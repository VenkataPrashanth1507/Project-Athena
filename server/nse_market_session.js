const CASH_EQUITY_HOLIDAYS_2026 = new Set([
  "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26",
  "2026-03-31", "2026-04-03", "2026-04-14", "2026-05-01",
  "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02",
  "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25",
]);

/** Regular NSE cash-equity session state in Asia/Kolkata.
 * The holiday calendar is deliberately bounded to 2026; unknown years fail closed.
 */
export function getNseCashMarketState(date = new Date()) {
  if (!(date instanceof Date) || !Number.isFinite(date.getTime())) {
    throw new TypeError("A valid date is required for the NSE session check.");
  }
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Kolkata",
    year: "numeric", month: "2-digit", day: "2-digit",
    weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(date);
  const value = {};
  for (const part of parts) value[part.type] = part.value;
  const localDate = value.year + "-" + value.month + "-" + value.day;
  const minutes = Number(value.hour) * 60 + Number(value.minute);
  const base = { localDate, timezone: "Asia/Kolkata", regularSession: "09:15-15:30 IST" };

  if (value.year !== "2026") {
    return { ...base, isOpen: false, status: "calendar_unavailable", reason: "The configured NSE holiday calendar is verified only through 2026-12-31." };
  }
  if (value.weekday === "Sat" || value.weekday === "Sun" || CASH_EQUITY_HOLIDAYS_2026.has(localDate)) {
    return { ...base, isOpen: false, status: "market_closed", reason: "NSE cash equities are not in a regular trading session today." };
  }
  if (minutes < 555) {
    return { ...base, isOpen: false, status: "market_closed", reason: "The regular NSE cash session has not opened." };
  }
  if (minutes >= 930) {
    return { ...base, isOpen: false, status: "market_closed", reason: "The regular NSE cash session has closed." };
  }
  return { ...base, isOpen: true, status: "market_open", reason: "Regular NSE cash-equity session is open." };
}
