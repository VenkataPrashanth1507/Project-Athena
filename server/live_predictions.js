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

export function nextNseSession(afterDate, calendar) {
  const datePattern = /^\d{4}-\d{2}-\d{2}$/;
  if (!datePattern.test(String(afterDate || "")) ||
      !calendar || typeof calendar !== "object" ||
      !Array.isArray(calendar.holidays) ||
      !Array.isArray(calendar.specialSessions)) return null;

  const holidays = new Set(calendar.holidays.map((row) => String(row?.date || "")));
  const specialSessions = new Set(calendar.specialSessions.map((row) => String(row?.date || "")));
  const coverageEnd = String(calendar.coverageEnd || "");
  if (!datePattern.test(coverageEnd)) return null;

  const start = Date.parse(afterDate + "T00:00:00Z");
  for (let offset = 1; offset <= 45; offset += 1) {
    const date = new Date(start + offset * 86_400_000);
    const iso = date.toISOString().slice(0, 10);
    if (iso > coverageEnd) return null;
    if (specialSessions.has(iso)) return iso;
    const day = date.getUTCDay();
    if (day !== 0 && day !== 6 && !holidays.has(iso)) return iso;
  }
  return null;
}

export function buildNativeFocusForecast({
  focus, shadow, calendar, today,
}) {
  const datePattern = /^\d{4}-\d{2}-\d{2}$/;
  if (!focus || typeof focus !== "object" || focus.focusContractVersion !== 2 ||
      !datePattern.test(String(focus.asOf || "")) || !Array.isArray(focus.candidates) ||
      !["available", "no_discoveries"].includes(String(focus.discoveryStatus || ""))) {
    return {
      status: "data_blocked",
      reason: "The native focus pointer is missing, malformed or on an obsolete schema. Rebuild it from the validated shadow snapshot."
    };
  }
  if (!shadow || typeof shadow !== "object" || shadow.status !== "shadow_rankings_only" ||
      shadow.asOf !== focus.asOf) {
    return {
      status: "data_blocked",
      reason: "The focus list does not match the current shadow-ranking session. A stale or mismatched list will not be published."
    };
  }
  const currentDate = String(today || "");
  if (!datePattern.test(currentDate)) {
    return { status: "data_blocked", reason: "A valid India-local current date is required for forecast freshness." };
  }
  const focusTime = Date.parse(focus.asOf + "T00:00:00Z");
  const todayTime = Date.parse(currentDate + "T00:00:00Z");
  const ageDays = Math.floor((todayTime - focusTime) / 86_400_000);
  if (!Number.isFinite(ageDays) || ageDays < 0 || ageDays > 4) {
    return {
      status: "stale_forecast",
      reason: "The latest verified focus session is future-dated or older than four calendar days."
    };
  }
  const targetSession = nextNseSession(focus.asOf, calendar);
  if (!targetSession) {
    return {
      status: "data_blocked",
      reason: "The official NSE calendar does not provide a verified next trading session. Update the holiday calendar before publishing."
    };
  }
  if (targetSession < currentDate) {
    return {
      status: "stale_forecast",
      reason: "The target NSE session is earlier than the current India-local date."
    };
  }

  const noResearchDiscoveries = focus.noResearchDiscoveries === true ||
    (focus.candidates.length === 0 && focus.discoveryStatus === "no_discoveries");
  return {
    status: "available",
    source: "Athena native daily focus list",
    forecastDate: currentDate,
    targetSession,
    discoveryAsOf: focus.asOf,
    batchId: "ATHENA-FOCUS-" + focus.asOf,
    publishedAt: focus.generatedAt || null,
    dataCutoff: shadow.createdAt || null,
    discoveryStatus: noResearchDiscoveries ? "no_discoveries" : "available",
    noResearchDiscoveries,
    noExecutableCandidates: true,
    paperTradeCandidateCount: 0,
    modelStatus: "blocked_untrained",
    tradeFilterStatus: "not_certified",
    researchCandidates: focus.candidates,
    candidates: [],
    message: "NSE Monitor uses the latest validated native Athena focus list. Scores and risk-adjusted ordering are heuristic research priorities, not fitted-model predictions. Entry confirmation and Trade Filter remain separate."
  };
}

export function selectForecastResearchCandidates(researchRows, symbolMap, isinMap, limit = 10) {
  const max = Math.max(1, Math.min(20, Number.isInteger(limit) ? limit : 10));
  if (!Array.isArray(researchRows) || !symbolMap || !isinMap) return [];

  const unique = new Map();
  for (let index = 0; index < researchRows.length; index += 1) {
    const row = researchRows[index];
    const symbol = String(row?.symbol || "").trim().toUpperCase();
    const isin = String(row?.isin || "").trim().toUpperCase();
    const series = String(row?.series || "EQ").trim().toUpperCase();
    const marketCapClass = String(row?.marketCapClass || "").trim();
    if (!SYMBOL_RE.test(symbol) || !ISIN_RE.test(isin) ||
        series !== "EQ" ||
        (row?.assetClass && row.assetClass !== "Equity") ||
        !ELIGIBLE_CLASSES.has(marketCapClass) ||
        symbolMap[symbol] !== marketCapClass ||
        isinMap[isin] !== marketCapClass) continue;

    const key = symbol + "|" + isin;
    if (unique.has(key)) continue;

    const rawRank = Number(row?.rank);
    const rank = Number.isInteger(rawRank) && rawRank > 0 ? rawRank : index + 1;
    unique.set(key, {
      symbol,
      isin,
      series: "EQ",
      assetClass: "Equity",
      marketCapClass,
      rank,
      consensusScore: optionalNumber(row?.consensusScore),
      scoreType: String(row?.scoreType || "Uncalibrated forecast consensus score; not a probability or expected return"),
      // Heuristic ranker agreement is not statistical prediction confidence.
      confidence: "Not predictive",
      rankerAgreement: String(row?.rankerAgreement ||
        (optionalNumber(row?.rankerSupport) !== null
          ? optionalNumber(row?.rankerSupport) + "/3 rankers"
          : "Agreement not supplied")),
      rankerSupport: optionalNumber(row?.rankerSupport),
      meanEngineRank: optionalNumber(row?.meanEngineRank),
      engineRanks: row?.engineRanks && typeof row.engineRanks === "object" ? row.engineRanks : {},
      evidenceFamilyCount: optionalNumber(row?.evidenceFamilyCount),
      evidenceFamilies: Array.isArray(row?.evidenceFamilies) ? row.evidenceFamilies.map(String) : [],
      candidateTier: String(row?.candidateTier || "Research only"),
      rationale: Array.isArray(row?.rationale) ? row.rationale.map(String) :
        row?.rationale ? [String(row.rationale)] : [],
      riskFlags: Array.isArray(row?.riskFlags) ? row.riskFlags.map(String) :
        row?.riskFlags ? [String(row.riskFlags)] : [],
      featureCompleteness: row?.featureCompleteness && typeof row.featureCompleteness === "object"
        ? row.featureCompleteness : null,
      entryStatus: String(row?.entryStatus || "not_assessed"),
      entryConfirmed: false,
      entryReasons: Array.isArray(row?.entryReasons) ? row.entryReasons.map(String) : [],
      entryScoringVersion: optionalNumber(row?.entryScoringVersion),
      entryOpportunityScore: optionalNumber(row?.entryOpportunityScore ?? row?.riskAdjustedResearchScore),
      entryOpportunityScoreType: String(row?.entryOpportunityScoreType || "Heuristic entry-opportunity screen; not an expected return, probability or forecast."),
      riskPenaltyPoints: optionalNumber(row?.riskPenaltyPoints),
      riskAdjustedResearchScore: optionalNumber(row?.riskAdjustedResearchScore),
      tradeabilityStatus: String(row?.tradeabilityStatus || "Research only · paper-trade eligibility not certified"),
      paperTradeEligible: false,
    });
  }

  return [...unique.values()]
    .sort((a, b) => a.rank - b.rank || a.symbol.localeCompare(b.symbol))
    .slice(0, max);
}

export function buildFreeResearchSnapshot({
  candidates, stocks, forecast = {},
  receivedAt = new Date().toISOString(), feedFreshness = null,
}) {
  if (!Array.isArray(candidates) || !Array.isArray(stocks)) {
    throw new TypeError("Forecast candidate and market quote arrays are required");
  }
  const quoteBySymbol = new Map();
  const quoteByIsin = new Map();
  for (const quote of stocks) {
    const symbol = String(quote?.symbol || "").trim().toUpperCase();
    const isin = String(quote?.isin || "").trim().toUpperCase();
    const series = String(quote?.series || "").trim().toUpperCase();
    if (series !== "EQ") continue;
    if (symbol) quoteBySymbol.set(symbol, quote);
    if (/^INE[A-Z0-9]{9}$/.test(isin)) quoteByIsin.set(isin, quote);
  }

  const rows = candidates.map((candidate, index) => {
    const candidateIsin = String(candidate.isin || "").trim().toUpperCase();
    const candidateSymbol = String(candidate.symbol || "").trim().toUpperCase();
    const quote = quoteByIsin.get(candidateIsin) || quoteBySymbol.get(candidateSymbol) || null;
    return {
      rank: candidate.rank || index + 1,
      symbol: candidate.symbol,
      isin: candidate.isin,
      marketCapClass: candidate.marketCapClass,
      consensusScore: candidate.consensusScore ?? null,
      scoreType: candidate.scoreType || null,
      confidence: "Not predictive",
      rankerAgreement: candidate.rankerAgreement || null,
      rankerSupport: candidate.rankerSupport ?? null,
      meanEngineRank: candidate.meanEngineRank ?? null,
      engineRanks: candidate.engineRanks || {},
      evidenceFamilyCount: candidate.evidenceFamilyCount ?? null,
      evidenceFamilies: candidate.evidenceFamilies || [],
      candidateTier: candidate.candidateTier || "Research only",
      rationale: candidate.rationale || [],
      riskFlags: candidate.riskFlags || [],
      featureCompleteness: candidate.featureCompleteness || null,
      entryStatus: candidate.entryStatus || "not_assessed",
      entryConfirmed: false,
      entryReasons: candidate.entryReasons || [],
      riskPenaltyPoints: candidate.riskPenaltyPoints ?? null,
      riskAdjustedResearchScore: candidate.riskAdjustedResearchScore ?? null,
      tradeabilityStatus: candidate.tradeabilityStatus || "Research only · paper-trade eligibility not certified",
      paperTradeEligible: false,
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
      lastTradeTime: quote?.lastTradeTime || null,
      quoteAgeSeconds: optionalNumber(quote?.quoteAgeSeconds),
      lastTradeAgeSeconds: optionalNumber(quote?.lastTradeAgeSeconds),
      depthAvailable: quote?.depthAvailable === true,
      bestBid: optionalNumber(quote?.bestBid),
      bestAsk: optionalNumber(quote?.bestAsk),
      spreadPct: optionalNumber(quote?.spreadPct),
      quoteFresh: quote?.quoteFresh === true,
      displayOnly: true,
    };
  });

  const quoted = rows.filter((row) => row.quoteAvailable).length;
  const noResearchDiscoveries = typeof forecast.noResearchDiscoveries === "boolean"
    ? forecast.noResearchDiscoveries
    : null;
  const status = candidates.length === 0 && noResearchDiscoveries === true
    ? "no_candidates"
    : quoted > 0 ? "connected" : "data_unavailable";

  return {
    engine: "athena_native_focus_market_monitor_v4",
    status,
    source: "Upstox Full Market Quotes V3",
    candidateSource: "Athena native daily focus list · risk-adjusted research priority",
    candidateListType: "native_daily_research_focus",
    dataMode: "private_upstox_live_snapshot",
    expectedDelay: "Request-time Upstox V3 quote snapshot; feed age and last-trade age are reported separately.",
    capturedAt: receivedAt,
    forecastDate: forecast.forecastDate || null,
    targetSession: forecast.targetSession || null,
    discoveryAsOf: forecast.discoveryAsOf || null,
    forecastBatchId: forecast.batchId || null,
    forecastPublishedAt: forecast.publishedAt || null,
    forecastDataCutoff: forecast.dataCutoff || null,
    discoveryStatus: forecast.discoveryStatus || "unavailable",
    noResearchDiscoveries,
    noExecutableCandidates: forecast.noExecutableCandidates === true,
    paperTradeCandidateCount: Number.isInteger(forecast.paperTradeCandidateCount)
      ? forecast.paperTradeCandidateCount
      : Array.isArray(forecast.candidates) ? forecast.candidates.length : 0,
    modelStatus: forecast.modelStatus || "not_supplied",
    tradeFilterStatus: forecast.tradeFilterStatus || "not_supplied",
    candidateCount: candidates.length,
    quotesReceived: quoted,
    rows,
    feedFreshness,
    signalPolicy: "Candidates come from the latest validated Athena native daily focus list. RRF and risk-adjusted scores are heuristic research priorities, not predictions or probabilities. Upstox quotes are private, display-only snapshots and never feed into forecast scoring; entry confirmation and paper-trade admission are separate fail-closed gates.",
    limitations: [
      "The candidate list is sourced from the latest validated native Athena focus pointer and cross-checked against the matching shadow-ranking session; no historical Radar or assistant-list fallback is used.",
      "The consensus score is uncalibrated and must not be interpreted as a win probability, expected return or predicted price.",
      "Research discoveries are not paper-trade approvals. Paper-trade admission remains a separate, stricter gate.",
      "Upstox market data is restricted to this account holder's private use and must not be redistributed or shown to other users.",
      "A quote snapshot is not a guaranteed fill. Top-five depth is informational and paper-trade admission remains separate.",
      "A quote is fresh only when feed and last-trade timestamps are within 120 seconds and a two-sided top-of-book is present.",
      "The native candlestick chart uses the separately configured authorised OHLCV provider; quote snapshots are never converted into candles.",
      "Missing values and stale timestamps remain null/stale and are never inferred or replaced with NSE cache values.",
    ],
  };
}

function optionalNumber(value) {
  return value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value)) ? Number(value) : null;
}
