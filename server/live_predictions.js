const ELIGIBLE_CLASSES = new Set(["Small Cap", "Mid Cap"]);
const SYMBOL_RE = /^[A-Z0-9&.-]{1,30}$/;
const ISIN_RE = /^INE[A-Z0-9]{9}$/;

export function selectLiveCandidates(radarRows, symbolMap, isinMap, limit = 10) {
  const max = Math.max(1, Math.min(20, Number.isInteger(limit) ? limit : 10));
  if (!Array.isArray(radarRows) || !symbolMap || !isinMap) return [];

  const unique = new Map();
  for (const row of radarRows) {
    const symbol = String(row?.symbol || "").trim().toUpperCase();
    const isin = String(row?.isin || "").trim().toUpperCase();
    const marketCapClass = String(row?.marketCapClass || "");
    if (!SYMBOL_RE.test(symbol) || !ISIN_RE.test(isin) ||
        String(row?.series || "").toUpperCase() !== "EQ" ||
        row?.assetClass !== "Equity" ||
        !ELIGIBLE_CLASSES.has(marketCapClass) ||
        symbolMap[symbol] !== marketCapClass ||
        isinMap[isin] !== marketCapClass) continue;

    const key = symbol + "|" + isin;
    if (unique.has(key)) continue;
    unique.set(key, {
      symbol, isin, series: "EQ", assetClass: "Equity", marketCapClass,
      radarScore: optionalNumber(row.score),
      liquidity: String(row.liquidity || "Unclassified"),
      medianTurnoverCr: optionalNumber(row.medianTurnover),
      evidenceComponents: optionalNumber(row.evidenceComponents),
    });
  }

  return [...unique.values()]
    .sort((a, b) =>
      (b.radarScore ?? -Infinity) - (a.radarScore ?? -Infinity) ||
      (b.medianTurnoverCr ?? -Infinity) - (a.medianTurnoverCr ?? -Infinity) ||
      a.symbol.localeCompare(b.symbol))
    .slice(0, max);
}

export function buildFreeResearchSnapshot({
  candidates, stocks, radarSessionDate = null, radarBuiltAt = null,
  receivedAt = new Date().toISOString(), feedFreshness = null,
}) {
  if (!Array.isArray(candidates) || !Array.isArray(stocks)) {
    throw new TypeError("Candidate and NSE quote arrays are required");
  }
  const quoteBySymbol = new Map();
  for (const quote of stocks) {
    const symbol = String(quote?.symbol || "").trim().toUpperCase();
    const series = String(quote?.series || "").trim().toUpperCase();
    if (!symbol || series !== "EQ") continue;
    quoteBySymbol.set(symbol, quote);
  }

  const rows = candidates.map((candidate, index) => {
    const quote = quoteBySymbol.get(candidate.symbol) || null;
    return {
      rank: index + 1,
      symbol: candidate.symbol,
      isin: candidate.isin,
      marketCapClass: candidate.marketCapClass,
      radarScore: candidate.radarScore,
      liquidity: candidate.liquidity,
      quoteAvailable: Boolean(quote && optionalNumber(quote.ltp) !== null && optionalNumber(quote.ltp) > 0),
      ltp: quote ? optionalNumber(quote.ltp) : null,
      open: quote ? optionalNumber(quote.open) : null,
      high: quote ? optionalNumber(quote.high) : null,
      low: quote ? optionalNumber(quote.low) : null,
      previousClose: quote ? optionalNumber(quote.previousClose) : null,
      changePct: quote ? optionalNumber(quote.changePct) : null,
      volume: quote ? optionalNumber(quote.volume) : null,
      sourceTimestamp: quote?.sourceTimestamp || null,
      receivedAt: quote?.receivedAt || receivedAt,
      displayOnly: true,
    };
  });

  const quoted = rows.filter((row) => row.quoteAvailable).length;
  return {
    engine: "athena_zero_budget_market_monitor_v1",
    status: quoted > 0 ? "connected" : "data_unavailable",
    source: "NSE CM Market MCP",
    dataMode: "delayed_informational_snapshot",
    expectedDelay: "Approximately 1–3 minutes; upstream cache freshness can vary.",
    capturedAt: receivedAt,
    radarSessionDate,
    radarBuiltAt,
    candidateCount: candidates.length,
    quotesReceived: quoted,
    rows,
    feedFreshness,
    signalPolicy: "No live prediction or trade signal is generated from this NSE MCP data.",
    limitations: [
      "NSE describes MCP data as informational and educational, not for real-time trading or commercial products.",
      "NSE MCP terms do not grant permission to train or fine-tune AI systems, models or algorithms on this data; this endpoint is display-only.",
      "This snapshot contains quotes, not a verified five-minute OHLCV history or order-book feed.",
      "The native candlestick chart uses the separately configured authorised OHLCV provider; NSE quote snapshots are never converted into candles.",
      "The Radar score is an independently generated historical EOD discovery heuristic, not a calibrated probability.",
      "A quote can be missing or have no source timestamp. Missing values remain null and are not inferred.",
    ],
  };
}

function optionalNumber(value) {
  return value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value)) ? Number(value) : null;
}

