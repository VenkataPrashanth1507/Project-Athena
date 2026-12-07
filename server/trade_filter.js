const ELIGIBLE_CLASSES = new Set(["Small Cap", "Mid Cap"]);
const ELIGIBLE_SERIES = new Set(["EQ"]);
const TIER_RULES = [
  { name: "Tier 1 · Exceptional", score: 70, evidence: 4, turnover: 5 },
  { name: "Tier 2 · Speculative", score: 45, evidence: 2, turnover: 0.25 },
];
const LIMITS = {
  maxSpreadPct: 0.5,
  minDepthCoverageMultiple: 5,
  maxMarketImpactPct: 0.25,
  minPriceBandHeadroomPct: 2,
  maxGapPct: 3,
};
const ISIN_RE = /^INE[A-Z0-9]{9}$/;

function number(value) {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function parseTimestamp(value) {
  if (typeof value !== "string" || !value.trim() ||
      !/(?:Z|[+-]\d{2}:\d{2})$/i.test(value.trim())) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function tierQualification(candidate) {
  const score = number(candidate.score);
  const evidence = number(candidate.evidenceComponents);
  const turnover = number(candidate.medianTurnover);
  if (String(candidate.series || "").trim().toUpperCase() !== "EQ") {
    return { tier: "Tier 3 · Radar only", flags: ["Only main-board EQ series can qualify for a paper-trade tier; BZ and other series remain Radar-only."] };
  }
  for (const rule of TIER_RULES) {
    if (score !== null && score >= rule.score && evidence !== null && evidence >= rule.evidence &&
        turnover !== null && turnover >= rule.turnover) return { tier: rule.name, flags: [] };
  }
  return { tier: "Tier 3 · Radar only", flags: ["Does not meet the initial transparent Tier 1/Tier 2 score, evidence and 20-session median-turnover heuristic."] };
}

function depthValue(levels) {
  if (!Array.isArray(levels) || !levels.length) return null;
  let total = 0;
  for (const level of levels) {
    const price = number(level?.price);
    const quantity = number(level?.quantity);
    if (price === null || quantity === null || price <= 0 || quantity < 0) return null;
    total += price * quantity;
  }
  return Number.isFinite(total) ? total : null;
}

function sweepVwap(levels, notional) {
  if (!Array.isArray(levels) || !levels.length || !(notional > 0)) return null;
  let remaining = notional;
  let filledQuantity = 0;
  let filledNotional = 0;
  for (const level of levels) {
    const price = number(level?.price);
    const quantity = number(level?.quantity);
    if (price === null || quantity === null || price <= 0 || quantity < 0) return null;
    const take = Math.min(quantity, remaining / price);
    filledQuantity += take;
    filledNotional += take * price;
    remaining -= take * price;
    if (remaining <= Math.max(0.01, notional * 1e-8)) break;
  }
  if (remaining > Math.max(0.01, notional * 1e-8) || filledQuantity <= 0) return null;
  return filledNotional / filledQuantity;
}

function marketImpactPct(quote, referenceOrderNotional) {
  const mid = number(quote.bestBid) !== null && number(quote.bestAsk) !== null
    ? (Number(quote.bestBid) + Number(quote.bestAsk)) / 2 : null;
  if (!(mid > 0) || !(referenceOrderNotional > 0)) return null;
  const buyVwap = sweepVwap(quote.askLevels5, referenceOrderNotional);
  const sellVwap = sweepVwap(quote.bidLevels5, referenceOrderNotional);
  if (buyVwap === null || sellVwap === null) return null;
  return Math.max((buyVwap - mid) / mid * 100, (mid - sellVwap) / mid * 100);
}

export function buildUpstoxObservation(quote, {
  identityVerified = null,
  sourceRightsConfirmed = null,
  referenceOrderNotional = null,
} = {}) {
  if (!quote || typeof quote !== "object") return null;
  const last = number(quote.last);
  const previousClose = number(quote.previousClose);
  const open = number(quote.open);
  const lower = number(quote.lowerCircuitLimit);
  const upper = number(quote.upperCircuitLimit);
  const headroom = last !== null && last > 0 && lower !== null && upper !== null && lower > 0 && upper >= lower
    ? Math.min((last - lower) / last * 100, (upper - last) / last * 100)
    : null;
  const gap = open !== null && open > 0 && previousClose !== null && previousClose > 0
    ? (open - previousClose) / previousClose * 100
    : null;
  const bidValue = number(quote.bidDepthValue5);
  const askValue = number(quote.askDepthValue5);
  const depthCoverage = referenceOrderNotional > 0 && bidValue !== null && askValue !== null
    ? Math.min(bidValue, askValue) / referenceOrderNotional
    : null;
  return {
    source: "Upstox Full Market Quote API v2",
    sourceAuthorised: sourceRightsConfirmed === true ? true : sourceRightsConfirmed === false ? false : null,
    sourceLicenseReference: sourceRightsConfirmed === true
      ? "Operator acknowledgement: Upstox private account-holder use under the applicable API Usage Policy"
      : null,
    asOf: quote.timestamp || null,
    lastTradeTimestamp: quote.lastTradeTimestamp || null,
    receivedAt: quote.receivedAt || null,
    referenceOrderSize: referenceOrderNotional > 0 ? "INR " + referenceOrderNotional.toFixed(2) + " notional" : null,
    instrumentVerified: identityVerified === true ? true : identityVerified === false ? false : null,
    halted: null,
    restricted: null,
    quoteUsable: typeof quote.marketDataUsable === "boolean" ? quote.marketDataUsable : null,
    spreadPct: number(quote.spreadPct),
    depthCoverageMultiple: depthCoverage,
    marketImpactPct: marketImpactPct(quote, referenceOrderNotional),
    priceBandHeadroomPct: headroom,
    openingGapPct: gap,
    circuitLocked: null,
    surveillanceClear: null,
    corporateActionClear: null,
    stopDistancePct: null,
    volatility20Pct: null,
  };
}

export function evaluateTradeFilterCandidate(candidate, observation, now = new Date()) {
  const { tier, flags: tierFlags } = tierQualification(candidate || {});
  const symbol = String(candidate?.symbol || "").trim().toUpperCase();
  const series = String(candidate?.series || "").trim().toUpperCase();
  const category = String(candidate?.marketCapClass || "").trim();
  const isin = String(candidate?.isin || "").trim().toUpperCase();
  const flags = [...tierFlags];
  const checks = [];
  const check = (name, passed, detail) => {
    const status = passed === true ? "pass" : passed === false ? "fail" : "unverified";
    checks.push({ name, status, detail });
    if (status !== "pass") flags.push(detail);
  };

  let identity = null;
  if (candidate?.identityVerified === false) identity = false;
  else if (candidate?.identityVerified === true) identity = Boolean(symbol && series && ISIN_RE.test(isin));
  check("NSE instrument identity", identity,
    identity === false ? "Symbol/series/ISIN does not match the verified NSE security-master row."
      : identity === true ? "Exact NSE symbol/series/ISIN match verified against the current security-master-derived Radar universe."
      : "Exact NSE symbol/series/ISIN verification is unavailable.");

  const categoryOk = ELIGIBLE_CLASSES.has(category) ? true : category ? false : null;
  check("AMFI category", categoryOk, categoryOk === true ? "AMFI category eligible." : "AMFI Small/Mid-cap category is not verified as eligible.");
  const assetClass = String(candidate?.assetClass || "").trim();
  const equityOk = !series || !assetClass ? null : ELIGIBLE_SERIES.has(series) && assetClass === "Equity";
  check("Main-board common equity", equityOk, equityOk === true ? "Verified main-board EQ common equity." : "Only main-board EQ common equity is paper-trade eligible; BZ and other series remain research-only.");
  check("Radar tier", TIER_RULES.some((rule) => rule.name === tier), tier === "Tier 3 · Radar only" ? "Tier 3 is discovery-only." : "Tier 1/2 heuristic qualification.");

  const obs = observation && typeof observation === "object" ? observation : {};
  const source = String(obs.source || "").trim();
  const observedAt = parseTimestamp(obs.asOf);
  const current = now instanceof Date ? now.getTime() : Date.parse(now);
  if (!Number.isFinite(current)) throw new TypeError("now must be a valid timestamp");
  const ageMinutes = observedAt === null ? null : (current - observedAt) / 60000;
  let sourceAuthorised = null;
  if (obs.sourceAuthorised === false) sourceAuthorised = false;
  else if (obs.sourceAuthorised === true && String(obs.sourceLicenseReference || "").trim()) sourceAuthorised = true;
  let fresh = null;
  if (source && observedAt !== null && sourceAuthorised !== null) {
    fresh = sourceAuthorised && ageMinutes !== null && ageMinutes >= 0 && ageMinutes <= 15;
  }
  check("Timestamped licensed observations", fresh,
    fresh === false ? "Source timestamp is stale, future-dated or not valid for the declared source."
      : fresh === true ? "Fresh timestamped source observation."
      : "A named source, timestamp and verified source authorisation are required.");
  check("Source authorisation", sourceAuthorised,
    sourceAuthorised === true ? "Authorised private-use source attestation and permission reference verified."
      : sourceAuthorised === false ? "Source use is not authorised for this private research purpose."
      : "Private-use source attestation and licence/permission reference are missing.");
  const orderBasis = String(obs.referenceOrderSize || "").trim();
  check("Reference order-size basis", orderBasis ? true : null, "Depth and impact observations lack a declared reference paper-order size.");
  let instrumentStatus = null;
  if (obs.instrumentVerified === false || obs.halted === true || obs.restricted === true) instrumentStatus = false;
  else if (obs.instrumentVerified === true && obs.halted === false && obs.restricted === false) instrumentStatus = true;
  check("Instrument status", instrumentStatus, "Instrument identity, halt and restriction status are not all verified clear.");
  check("Quote integrity", typeof obs.quoteUsable === "boolean" ? obs.quoteUsable : null,
    "Quote snapshot or last-trade timestamp is missing/stale, or the two-sided book is unavailable.");

  const numericChecks = [
    ["Bid/ask spread", number(obs.spreadPct), 0, LIMITS.maxSpreadPct, "Spread unavailable or exceeds 0.50%."],
    ["Order-book depth", number(obs.depthCoverageMultiple), LIMITS.minDepthCoverageMultiple, null, "Verified depth coverage unavailable or below 5× the declared reference paper order."],
    ["Market impact", number(obs.marketImpactPct), 0, LIMITS.maxMarketImpactPct, "Reference-size market-impact estimate unavailable or exceeds 0.25%."],
    ["Price-band headroom", number(obs.priceBandHeadroomPct), LIMITS.minPriceBandHeadroomPct, null, "Official price-band headroom unavailable or below 2%."],
    ["Opening gap", number(obs.openingGapPct), -LIMITS.maxGapPct, LIMITS.maxGapPct, "Opening gap unavailable or exceeds ±3%; no gap confirmation may be inferred pre-open."],
  ];
  for (const [name, value, minimum, maximum, detail] of numericChecks) {
    let passed = value === null ? null : (minimum === null || value >= minimum) && (maximum === null || value <= maximum);
    if (name === "Opening gap" && value !== null) passed = Math.abs(value) <= LIMITS.maxGapPct;
    check(name, passed, detail);
  }

  let circuitStatus = null;
  if (obs.circuitLocked === true || obs.surveillanceClear === false) circuitStatus = false;
  else if (obs.circuitLocked === false && obs.surveillanceClear === true) circuitStatus = true;
  check("Circuit and surveillance", circuitStatus, "Official circuit-lock and surveillance clearance are not both verified.");
  check("Corporate actions", typeof obs.corporateActionClear === "boolean" ? obs.corporateActionClear : null,
    "Corporate-action and event-risk checks are not confirmed clear.");

  const stop = number(obs.stopDistancePct);
  const vol20 = number(obs.volatility20Pct);
  const headroom = number(obs.priceBandHeadroomPct);
  const stopOk = stop === null || vol20 === null || headroom === null
    ? null : stop > 0 && stop >= 1.5 * vol20 && stop < headroom;
  check("Stop-loss feasibility", stopOk, "A volatility-aware stop cannot be verified inside available price-band headroom.");

  const eligible = TIER_RULES.some((rule) => rule.name === tier) && checks.every((item) => item.status === "pass");
  const tradeabilityStatus = eligible ? "conditional_paper_candidate"
    : series === "EQ" && ELIGIBLE_CLASSES.has(category) ? "research_only" : "untradeable";
  return {
    symbol, series, isin,
    marketCapClass: category,
    score: number(candidate?.score),
    medianTurnover: number(candidate?.medianTurnover),
    ret1: number(candidate?.ret1),
    ret5: number(candidate?.ret5),
    relVol: number(candidate?.relVol),
    candidateTier: tier,
    paperTradeEligible: Boolean(eligible),
    tradeabilityStatus,
    checks,
    riskFlags: [...new Set(flags)],
    observationSource: source || null,
    observationAsOf: obs.asOf || null,
    observationAgeMinutes: ageMinutes === null ? null : Number(Math.max(0, ageMinutes).toFixed(2)),
    limits: { ...LIMITS },
    requiredControls: [
      "Reconfirm the official price band and surveillance status immediately before paper entry.",
      "Use a fresh timestamped bid/ask and depth snapshot; daily OHLCV is not order flow.",
      "Recompute gap, market impact and volatility-aware stop against the declared reference order size.",
      "Tier 2 requires reduced relative paper sizing; no fixed rupee allocation is assumed.",
    ],
  };
}

export function evaluateTradeFilterUniverse(candidates, observations = {}, now = new Date()) {
  const results = (Array.isArray(candidates) ? candidates : []).map((candidate) => {
    const key = String(candidate?.symbol || "").toUpperCase() + ":" + String(candidate?.series || "").toUpperCase();
    return evaluateTradeFilterCandidate(candidate, observations[key] || null, now);
  });
  return {
    status: results.length ? "available" : "empty",
    asOf: (now instanceof Date ? now : new Date(now)).toISOString(),
    mode: "fail_closed",
    candidateCount: results.length,
    conditionalPaperEligible: results.filter((row) => row.paperTradeEligible).length,
    researchOnly: results.filter((row) => row.tradeabilityStatus === "research_only").length,
    untradeable: results.filter((row) => row.tradeabilityStatus === "untradeable").length,
    dataLimitations: [
      "No spread, depth, market-impact, official circuit/surveillance or opening-gap values are inferred from daily OHLCV.",
      "Live observations must be timestamped, provider-attributed and no older than 15 minutes.",
      "Reference-order depth and market-impact estimates use the same declared notional and only the top five visible levels.",
      "Missing halt/restriction, surveillance, corporate-action or stop-distance evidence remains unverified.",
    ],
    candidates: results,
  };
}
