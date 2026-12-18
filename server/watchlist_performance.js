import { analyzeCandlesticks } from "./technical_analysis.js";

function finite(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}
function round(value, digits = 2) {
  return Number.isFinite(value) ? Number(value.toFixed(digits)) : null;
}
function pct(value, base) {
  return Number.isFinite(value) && Number.isFinite(base) && base > 0
    ? ((value - base) / base) * 100 : null;
}
function indiaParts(value) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    weekday: "short", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(value instanceof Date ? value : new Date(value));
  return Object.fromEntries(parts.map((part) => [part.type, part.value]));
}
export function isCashSessionOpen(now = new Date()) {
  const p = indiaParts(now);
  if (p.weekday === "Sat" || p.weekday === "Sun") return false;
  const minutes = Number(p.hour) * 60 + Number(p.minute);
  return minutes >= 555 && minutes <= 930;
}
export function isAfterCashClose(now = new Date()) {
  const p = indiaParts(now);
  if (p.weekday === "Sat" || p.weekday === "Sun") return true;
  return Number(p.hour) * 60 + Number(p.minute) >= 945;
}

function candleDate(candle) {
  return String(candle?.sessionDate || candle?.date || "").slice(0, 10);
}
function technicalDrivers(report, latest, previous, dailyChangePct, openingGapPct) {
  if (!report || !latest) return [];
  const drivers = [];
  const indicators = report.indicators || {};
  const volumeRatio = finite(indicators.volumeRatio20);
  const ema20 = finite(indicators.ema20);
  const ema50 = finite(indicators.ema50);
  const rsi14 = finite(indicators.rsi14);
  const prior20High = finite(indicators.prior20High);
  const prior20Low = finite(indicators.prior20Low);
  const range = latest.high - latest.low;
  const closeLocation = range > 0 ? (latest.close - latest.low) / range : null;

  if (volumeRatio !== null && volumeRatio >= 1.5) {
    drivers.push({
      type: "volume",
      direction: latest.close >= latest.open ? "positive" : "negative",
      text: "Completed-session volume was " + round(volumeRatio, 2) +
        "× the prior 20-session average. This confirms elevated participation, not the identity of buyers or sellers.",
    });
  }
  if (prior20High !== null && latest.close > prior20High) {
    drivers.push({ type: "breakout", direction: "positive",
      text: "The session closed above the prior 20-session high, a price breakout reference." });
  } else if (prior20Low !== null && latest.close < prior20Low) {
    drivers.push({ type: "breakdown", direction: "negative",
      text: "The session closed below the prior 20-session low, a breakdown reference." });
  }
  if (ema20 !== null && ema50 !== null) {
    if (latest.close > ema20 && ema20 > ema50) {
      drivers.push({ type: "trend", direction: "positive", text: "Close > EMA20 > EMA50, showing bullish daily trend alignment." });
    } else if (latest.close < ema20 && ema20 < ema50) {
      drivers.push({ type: "trend", direction: "negative", text: "Close < EMA20 < EMA50, showing bearish daily trend alignment." });
    }
  }
  if (rsi14 !== null) {
    if (rsi14 >= 70) drivers.push({ type: "momentum", direction: "caution", text: "RSI(14) was " + round(rsi14) + ", an overbought reading that can also mean the move is extended." });
    else if (rsi14 >= 55) drivers.push({ type: "momentum", direction: "positive", text: "RSI(14) was " + round(rsi14) + ", consistent with positive momentum." });
    else if (rsi14 <= 45) drivers.push({ type: "momentum", direction: "negative", text: "RSI(14) was " + round(rsi14) + ", showing weak momentum." });
  }
  if (dailyChangePct !== null && dailyChangePct >= 2) {
    drivers.push({
      type: "daily_performance",
      direction: "positive",
      text: "The stock is up " + round(dailyChangePct) + "% versus the previous close. This confirms the size of the move, not its cause.",
    });
  } else if (dailyChangePct !== null && dailyChangePct <= -2) {
    drivers.push({
      type: "daily_performance",
      direction: "negative",
      text: "The stock is down " + round(Math.abs(dailyChangePct)) + "% versus the previous close. The move's cause still requires independent evidence.",
    });
  }
  if (openingGapPct !== null && Math.abs(openingGapPct) >= 1.5) {
    drivers.push({
      type: "gap",
      direction: openingGapPct > 0 ? "positive" : "negative",
      text: "The stock opened " + (openingGapPct > 0 ? "up " : "down ") + round(Math.abs(openingGapPct)) +
        "% versus the previous close. Gap continuation/reversal needs separate scrutiny.",
    });
  }
  if (closeLocation !== null && closeLocation >= 0.8) {
    drivers.push({ type: "close_strength", direction: "positive", text: "The session closed in the top 20% of its daily range, indicating buyers retained control into the close." });
  } else if (closeLocation !== null && closeLocation <= 0.2) {
    drivers.push({ type: "close_weakness", direction: "negative", text: "The session closed in the bottom 20% of its daily range, indicating sellers retained control into the close." });
  }
  for (const pattern of report.latestPatterns || []) {
    drivers.push({ type: "candlestick_pattern", direction: String(pattern.bias || "neutral").toLowerCase(),
      text: pattern.name + ": " + pattern.reason });
  }
  if (previous && latest.close === previous.close) {
    drivers.push({ type: "price", direction: "neutral", text: "The latest close was unchanged from the previous session." });
  }
  if (!drivers.length) drivers.push({ type: "mixed", direction: "neutral", text: "No standout volume, breakout, trend or candle-pattern driver was identified in the available daily history." });
  return drivers;
}

/**
 * Compare a Watchlist instrument's latest completed Upstox Historical Candle V3 session with
 * optional Upstox Full Market Quotes V3 quote data, and attach an explainable daily technical read.
 * Technical evidence is descriptive; it is not a causal attribution or signal.
 */
export function buildWatchlistPerformance({ instrument, quote = null, candles, now = new Date() } = {}) {
  const symbol = String(instrument?.symbol || quote?.symbol || "").trim().toUpperCase();
  const series = String(instrument?.series || "EQ").trim().toUpperCase();
  if (!/^[A-Z0-9&.-]{1,30}$/.test(symbol)) throw new TypeError("A valid Upstox symbol is required.");
  if (!Array.isArray(candles)) throw new TypeError("Verified daily candles are required.");

  const p = indiaParts(now);
  const today = p.year + "-" + p.month + "-" + p.day;
  const marketOpen = isCashSessionOpen(now);
  const completed = candles
    .filter((candle) => /^\d{4}-\d{2}-\d{2}$/.test(candleDate(candle)))
    .filter((candle) => marketOpen ? candleDate(candle) < today : candleDate(candle) <= today)
    .slice()
    .sort((a, b) => candleDate(a).localeCompare(candleDate(b)));

  if (completed.length < 2) {
    throw new RangeError("At least two completed Upstox daily candles are required to calculate performance.");
  }
  const latest = completed[completed.length - 1];
  const previous = completed[completed.length - 2];
  const historicalDailyPct = pct(finite(latest.close), finite(previous.close));
  const historicalIntradayPct = pct(finite(latest.close), finite(latest.open));
  const openingGapPct = pct(finite(latest.open), finite(previous.close));
  let technical = null;
  let technicalStatus = "insufficient_history";
  if (completed.length >= 30) {
    try {
      technical = analyzeCandlesticks(symbol, completed);
      technicalStatus = "available";
    } catch (error) {
      technicalStatus = "analysis_unavailable";
    }
  }
  const liveQuoteUsable = quote?.quoteFresh === true && quote?.lastTradeFresh === true &&
    finite(quote?.last) !== null && finite(quote?.last) > 0;
  const livePrice = liveQuoteUsable ? finite(quote.last) : null;
  const referencePrice = livePrice ?? finite(latest.close);
  const dailyChangePct = liveQuoteUsable ? finite(quote.changePct) : historicalDailyPct;
  const intradayChangePct = liveQuoteUsable
    ? pct(livePrice, finite(quote.open))
    : historicalIntradayPct;
  const volume = liveQuoteUsable && finite(quote.volume) !== null
    ? finite(quote.volume) : finite(latest.volume);
  const volumeSource = liveQuoteUsable && finite(quote.volume) !== null
    ? "Upstox Full Market Quotes V3 live quote · session-to-date"
    : "Upstox Historical Candle V3 completed daily candle";
  const averageVolume20 = finite(technical?.indicators?.averageVolume20);
  const volumeRatio20 = liveQuoteUsable && volume !== null && averageVolume20 > 0
    ? volume / averageVolume20
    : finite(technical?.indicators?.volumeRatio20);
  const volumeRatioBasis = liveQuoteUsable
    ? "Current Upstox session-to-date volume / prior 20-session full-day average; provisional until close"
    : "Latest completed Upstox daily volume / prior 20-session average";
  const quoteStatus = liveQuoteUsable ? "fresh" : quote ? (quote.marketDataStatus || "stale_or_incomplete") : "not_returned";

  const levels = technical?.levels || { support: null, resistance: null };
  const support = finite(levels.support);
  const resistance = finite(levels.resistance);
  const supportDistancePct = support !== null && referencePrice > 0
    ? ((referencePrice - support) / referencePrice) * 100 : null;
  const resistanceDistancePct = resistance !== null && referencePrice > 0
    ? ((resistance - referencePrice) / referencePrice) * 100 : null;
  const drivers = technicalDrivers(technical, latest, previous, dailyChangePct, openingGapPct);
  const strongMover = dailyChangePct !== null && dailyChangePct >= 2;
  const weakMover = dailyChangePct !== null && dailyChangePct <= -2;

  return {
    symbol, series,
    status: "available",
    sessionDate: candleDate(latest),
    previousSessionDate: candleDate(previous),
    marketSessionOpen: marketOpen,
    price: referencePrice,
    livePrice,
    priceSource: liveQuoteUsable ? "Upstox Full Market Quotes V3 live quote snapshot" : "Upstox Historical Candle V3 daily OHLCV",
    quoteStatus,
    quoteSourceTimestamp: liveQuoteUsable ? quote.timestamp : null,
    quoteLastTradeTimestamp: liveQuoteUsable ? quote.lastTradeTimestamp : null,
    dailyChangePct: round(dailyChangePct),
    intradayChangePct: round(intradayChangePct),
    changeBasis: liveQuoteUsable ? "current live quote versus previous close / session open" : "latest completed daily candle",
    volume: volume === null ? null : Math.round(volume),
    volumeSource,
    volumeRatio20,
    volumeRatioBasis,
    dailyOpen: finite(latest.open),
    dailyHigh: finite(latest.high),
    dailyLow: finite(latest.low),
    dailyClose: finite(latest.close),
    dailyVolume: finite(latest.volume) === null ? null : Math.round(finite(latest.volume)),
    openingGapPct: round(openingGapPct),
    support,
    resistance,
    supportDistancePct: round(supportDistancePct),
    resistanceDistancePct: round(resistanceDistancePct),
    supportMethod: levels.supportMethod || null,
    resistanceMethod: levels.resistanceMethod || null,
    strongMover,
    weakMover,
    technicalStatus,
    technical: technical ? {
      bias: technical.bias,
      evidenceScore: technical.evidenceScore,
      evidenceScoreMeaning: technical.evidenceScoreMeaning,
      summary: technical.summary,
      indicators: technical.indicators,
      levels: technical.levels,
      latestPatterns: technical.latestPatterns,
      evidence: technical.evidence,
      recommendation: technical.recommendation,
      warnings: technical.warnings,
    } : null,
    possibleTechnicalDrivers: drivers,
    attributionWarning: "Technical co-movements are evidence to inspect, not proof of causation. Company news, exchange filings, sector moves and broader-market drivers must be checked separately.",
  };
}
