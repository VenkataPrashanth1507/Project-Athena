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
      radarScore: Number.isFinite(Number(row.score)) ? Number(row.score) : null,
      liquidity: String(row.liquidity || "Unclassified"),
      medianTurnoverCr: Number.isFinite(Number(row.medianTurnover)) ? Number(row.medianTurnover) : null,
      evidenceComponents: Number.isFinite(Number(row.evidenceComponents)) ? Number(row.evidenceComponents) : null,
    });
  }

  return [...unique.values()]
    .sort((a, b) =>
      (b.radarScore ?? -Infinity) - (a.radarScore ?? -Infinity) ||
      (b.medianTurnoverCr ?? -Infinity) - (a.medianTurnoverCr ?? -Infinity) ||
      a.symbol.localeCompare(b.symbol))
    .slice(0, max);
}

async function mapWithConcurrency(items, concurrency, mapper) {
  const results = new Array(items.length);
  let next = 0;
  const workers = Array.from({ length: Math.min(concurrency, items.length) }, async () => {
    while (true) {
      const index = next++;
      if (index >= items.length) return;
      try {
        results[index] = await mapper(items[index], index);
      } catch (error) {
        results[index] = { status: "scan_item_failed", error: error instanceof Error ? error.message : "Scan item failed" };
      }
    }
  });
  await Promise.all(workers);
  return results;
}

function signalFor(snapshot) {
  const status = String(snapshot?.status || "data_unavailable");
  if (snapshot?.entryConfirmation === true) return "BULLISH_SETUP";
  if (status === "breakout_watch") return "BREAKOUT_WATCH";
  if (status === "outside_cash_session") return "OUTSIDE_SESSION";
  if (status === "provider_not_configured" || status === "provider_credentials_missing" ||
      status === "provider_request_failed" || status === "provider_http_error" ||
      status === "candle_validation_failed" || status === "invalid_or_ineligible_instrument") {
    return "DATA_UNAVAILABLE";
  }
  return "NO_CONFIRMED_SETUP";
}

export async function buildLivePredictionSnapshot({
  candidates,
  fetchSnapshot,
  now = new Date(),
  concurrency = 4,
}) {
  if (!Array.isArray(candidates) || typeof fetchSnapshot !== "function") {
    throw new TypeError("A candidate array and fetchSnapshot function are required");
  }
  const capturedAt = now instanceof Date ? now.toISOString() : new Date(now).toISOString();
  const snapshots = await mapWithConcurrency(candidates, Math.max(1, Math.min(5, concurrency)), fetchSnapshot);
  const rows = snapshots.map((snapshot, index) => {
    const candidate = candidates[index];
    const checks = Array.isArray(snapshot?.checks) ? snapshot.checks : [];
    const indicators = snapshot?.indicators || {};
    return {
      symbol: candidate.symbol,
      isin: candidate.isin,
      marketCapClass: candidate.marketCapClass,
      radarScore: candidate.radarScore,
      liquidity: candidate.liquidity,
      medianTurnoverCr: candidate.medianTurnoverCr,
      status: snapshot?.status || "data_unavailable",
      signal: signalFor(snapshot),
      checksPassed: Number.isFinite(Number(snapshot?.confirmationChecksPassed)) ? Number(snapshot.confirmationChecksPassed) : null,
      checksTotal: Number.isFinite(Number(snapshot?.confirmationChecksTotal)) ? Number(snapshot.confirmationChecksTotal) : 5,
      lastCompletedBarAt: snapshot?.sourceTimestamp || snapshot?.providerTimestamp || null,
      lastClose: Number.isFinite(Number(indicators.lastClose)) ? Number(indicators.lastClose) : null,
      openingRangeHigh: Number.isFinite(Number(indicators.openingRangeHigh)) ? Number(indicators.openingRangeHigh) : null,
      ema9: Number.isFinite(Number(indicators.ema9)) ? Number(indicators.ema9) : null,
      ema20: Number.isFinite(Number(indicators.ema20)) ? Number(indicators.ema20) : null,
      vwapProxy: Number.isFinite(Number(indicators.vwapProxy)) ? Number(indicators.vwapProxy) : null,
      volumeRatio: Number.isFinite(Number(indicators.latestVolumeVsPrior20BarMedian))
        ? Number(indicators.latestVolumeVsPrior20BarMedian) : null,
      reason: snapshot?.reason || snapshot?.error || (checks.length
        ? checks.filter((check) => !check.passed).map((check) => check.name).join("; ")
        : "No verified confirmation details returned."),
      provider: snapshot?.provider || "none",
      paperTradeApproval: false,
    };
  });

  const received = rows.filter((row) => row.lastCompletedBarAt).length;
  const confirmed = rows.filter((row) => row.signal === "BULLISH_SETUP").length;
  const watch = rows.filter((row) => row.signal === "BREAKOUT_WATCH").length;
  return {
    engine: "athena_live_intraday_signal_scan_v1",
    status: received > 0 ? "connected" : "data_unavailable",
    capturedAt,
    source: received > 0 ? "Upstox API V3 intraday candles" : "No authenticated candle data received",
    candleIntervalMinutes: 5,
    signalHorizon: "Exploratory next 1–3 completed five-minute bars",
    universeRule: "Verified main-board NSE EQ common equities in AMFI Small Cap or Mid Cap; symbol and ISIN mappings must agree.",
    candidateCount: candidates.length,
    candlesReceived: received,
    confirmedSetups: confirmed,
    breakoutWatches: watch,
    rows,
    limitations: [
      "The signal is a rule-based technical setup, not a calibrated probability or expected return.",
      "The 5-minute candle REST endpoint is refreshed by polling; it is not a tick-by-tick WebSocket stream.",
      "A candle confirmation is not a paper-trade approval. Spread, depth, impact, price bands, stops and risk sizing remain separate gates.",
      "No prediction is produced for an instrument without valid, fresh, complete candles.",
    ],
  };
}
