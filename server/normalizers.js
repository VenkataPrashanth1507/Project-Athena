const EXCLUDED_SERIES = new Set(["SM", "ST", "SZ"]);

function firstNumber(...values) {
  for (const value of values) {
    if (value === null || value === undefined || value === "") continue;
    const number = Number(String(value).replace(/,/g, ""));
    if (Number.isFinite(number)) return number;
  }
  return null;
}

export function mapMover(row, universe, side, timestamp) {
  const symbol = String(row?.symbol || row?.SYMBOL || "").trim().toUpperCase();
  if (!symbol) return null;

  const marketCapClass = universe[symbol];
  if (!["Small Cap", "Mid Cap"].includes(marketCapClass)) return null;

  const series = String(row?.series || row?.SERIES || "EQ").trim().toUpperCase();
  if (EXCLUDED_SERIES.has(series)) return null;

  const last = firstNumber(row?.ltp, row?.last, row?.lastPrice, row?.lastTradedPrice);
  const changePct = firstNumber(row?.perChange, row?.changePct, row?.pChange);
  if (last === null || changePct === null) return null;

  const turnoverLakh = firstNumber(row?.turnover, row?.value);
  return {
    symbol,
    series,
    marketCapClass,
    last,
    changePct,
    volume: firstNumber(row?.trade_quantity, row?.volume, row?.quantity),
    turnoverCr: turnoverLakh === null ? null : turnoverLakh / 100,
    high: firstNumber(row?.high, row?.dayHigh),
    side,
    timestamp: timestamp || null,
  };
}
