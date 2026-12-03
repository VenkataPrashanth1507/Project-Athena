/**
 * Athena intraday candle ingestion and price-action confirmation.
 * NSE CM MCP quote snapshots are deliberately not used as candles.
 */
const PROVIDER_NAME = "Upstox API v3";
const INTERVAL_MINUTES = 5;
const INTERVAL_MS = INTERVAL_MINUTES * 60_000;
const SESSION_OPEN_MINUTES = 9 * 60 + 15;
const SESSION_CLOSE_MINUTES = 15 * 60 + 30;
const ELIGIBLE_CLASSES = new Set(["Small Cap", "Mid Cap"]);

function finite(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function timestampMs(value) {
  if (typeof value === "number" || (typeof value === "string" && /^\d+(\.\d+)?$/.test(value))) {
    const n = Number(value);
    return n > 1e12 ? n : n * 1000;
  }
  const n = Date.parse(value);
  return Number.isFinite(n) ? n : null;
}

function indiaParts(date) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  }).formatToParts(date);
  return Object.fromEntries(parts.filter((p) => p.type !== "literal").map((p) => [p.type, p.value]));
}

function sessionMinute(date) {
  const p = indiaParts(date);
  return Number(p.hour) * 60 + Number(p.minute);
}

function localDate(date) {
  const p = indiaParts(date);
  return p.year + "-" + p.month + "-" + p.day;
}

function validCandidate(candidate) {
  return Boolean(
    candidate && /^[A-Z0-9&.-]{1,30}$/.test(String(candidate.symbol || "").toUpperCase()) &&
    String(candidate.series || "").toUpperCase() === "EQ" &&
    ELIGIBLE_CLASSES.has(String(candidate.marketCapClass || "")) &&
    /^INE[A-Z0-9]{9}$/.test(String(candidate.isin || "").toUpperCase())
  );
}

function normaliseRow(row, nowMs, sessionDate) {
  const values = Array.isArray(row)
    ? row
    : [row?.timestamp ?? row?.time, row?.open, row?.high, row?.low, row?.close, row?.volume];
  if (values.length < 6) throw new Error("Candle row must contain timestamp, OHLC and volume");
  const startMs = timestampMs(values[0]);
  const open = finite(values[1]);
  const high = finite(values[2]);
  const low = finite(values[3]);
  const close = finite(values[4]);
  const volume = finite(values[5]);
  if ([startMs, open, high, low, close, volume].some((x) => x === null)) {
    throw new Error("Candle contains a missing or non-numeric field");
  }
  if (startMs % INTERVAL_MS !== 0) {
    throw new Error("Candle timestamp is not aligned to a 5-minute boundary");
  }
  if (open <= 0 || high <= 0 || low <= 0 || close <= 0 || volume < 0 ||
      high < Math.max(open, close, low) || low > Math.min(open, close, high)) {
    throw new Error("Candle OHLCV integrity check failed");
  }
  const start = new Date(startMs);
  if (localDate(start) !== sessionDate) throw new Error("Provider returned a candle from a different session date");
  const minute = sessionMinute(start);
  if (minute < SESSION_OPEN_MINUTES || minute >= SESSION_CLOSE_MINUTES ||
      (minute - SESSION_OPEN_MINUTES) % INTERVAL_MINUTES !== 0) {
    throw new Error("Candle timestamp falls outside the NSE cash session or expected 5-minute grid");
  }
  const endMs = startMs + INTERVAL_MS;
  if (endMs > nowMs) return null;
  return { timestamp: start.toISOString(), startMs, endMs, open, high, low, close, volume, intervalMinutes: INTERVAL_MINUTES, complete: true };
}

export function normaliseUpstoxCandles(payload, { now = new Date() } = {}) {
  const nowMs = now instanceof Date ? now.getTime() : Date.parse(now);
  if (!Number.isFinite(nowMs)) throw new Error("A valid reference clock is required");
  const body = payload?.data && typeof payload.data === "object" ? payload.data : payload;
  if (body?.status && body.status !== "success") throw new Error("Upstox returned status: " + String(body.status));
  const rows = body?.candles;
  if (!Array.isArray(rows)) throw new Error("Upstox candle response did not contain a candles array");
  const sessionDate = localDate(new Date(nowMs));
  const candles = rows.map((row) => normaliseRow(row, nowMs, sessionDate))
    .filter(Boolean).sort((a, b) => a.startMs - b.startMs);
  const seen = new Set();
  for (const candle of candles) {
    if (seen.has(candle.startMs)) throw new Error("Duplicate 5-minute candle timestamp");
    seen.add(candle.startMs);
  }
  return candles;
}

function ema(values, period) {
  if (values.length < period) return null;
  const k = 2 / (period + 1);
  let value = values.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (const next of values.slice(period)) value = next * k + value * (1 - k);
  return value;
}

function median(values) {
  const sorted = values.filter((x) => Number.isFinite(x) && x >= 0).sort((a, b) => a - b);
  if (!sorted.length) return null;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function noTrade(status, reason, extras = {}) {
  return {
    engine: "athena_intraday_entry_confirmation_v1",
    status, entryConfirmation: false, paperTradeApproval: false,
    scoreMeaning: "Rule checks passed; this is not a probability, expected return or profit guarantee.",
    reason, ...extras,
  };
}

/**
 * Five initial rule checks: two closes above the first-15m range; EMA9>EMA20
 * and close>EMA9; close>OHLCV VWAP proxy; latest volume >=1.30x prior 20-bar
 * median; and close <=2% above VWAP proxy. These are unvalidated heuristics.
 */
export function evaluateIntradayEntry(candles, { now = new Date() } = {}) {
  const nowDate = now instanceof Date ? now : new Date(now);
  if (!Number.isFinite(nowDate.getTime())) throw new Error("A valid reference clock is required");
  const marketMinute = sessionMinute(nowDate);
  const weekday = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Kolkata", weekday: "short" }).format(nowDate);
  if (weekday === "Sat" || weekday === "Sun" || marketMinute < SESSION_OPEN_MINUTES || marketMinute >= SESSION_CLOSE_MINUTES) {
    return noTrade("outside_cash_session", "Outside NSE cash-market session hours; no fresh intraday entry setup is issued.");
  }
  if (!Array.isArray(candles) || candles.length < 21) {
    return noTrade("insufficient_completed_candles", "At least 21 completed 5-minute candles are required for initial trend and volume checks.", {
      candlesAvailable: Array.isArray(candles) ? candles.length : 0, candlesRequired: 21,
    });
  }
  const sorted = [...candles].sort((a, b) => a.startMs - b.startMs);
  const last = sorted[sorted.length - 1];
  const ageMinutes = (nowDate.getTime() - last.endMs) / 60_000;
  if (ageMinutes < 0 || ageMinutes > 10) {
    return noTrade("stale_candles", "Latest completed 5-minute candle is future-dated or more than 10 minutes old.", {
      latestCandle: last.timestamp, candleAgeMinutes: Math.round(ageMinutes * 100) / 100,
    });
  }
  // The session VWAP proxy is meaningful only when the provider has returned
  // the entire 5-minute sequence from the open through the latest completed bar.
  for (let i = 1; i < sorted.length; i++) {
    if (sorted[i].startMs - sorted[i - 1].startMs !== INTERVAL_MS) {
      return noTrade("missing_session_candles", "A 5-minute candle is missing within the session; the VWAP proxy and confirmation are withheld.", {
        previousCandle: sorted[i - 1].timestamp,
        nextCandle: sorted[i].timestamp,
      });
    }
  }
  const openingBars = sorted.filter((c) => {
    const m = sessionMinute(new Date(c.startMs));
    return m >= SESSION_OPEN_MINUTES && m < SESSION_OPEN_MINUTES + 15;
  });
  if (openingBars.length !== 3) return noTrade("opening_range_incomplete", "The first 15-minute opening range does not contain all three expected candles.");
  const openingRangeHigh = Math.max(...openingBars.map((c) => c.high));
  const closes = sorted.map((c) => c.close);
  const ema9 = ema(closes, 9);
  const ema20 = ema(closes, 20);
  const baselineVolume = median(sorted.slice(-21, -1).map((c) => c.volume));
  if (baselineVolume === null || baselineVolume <= 0 || ema9 === null || ema20 === null) {
    return noTrade("indicator_inputs_unavailable", "Trend or prior-volume baseline is unavailable; no substitute values are inferred.");
  }
  const latestVolumeRatio = last.volume / baselineVolume;
  const totalVolume = sorted.reduce((sum, c) => sum + c.volume, 0);
  const vwapProxy = totalVolume > 0
    ? sorted.reduce((sum, c) => sum + ((c.high + c.low + c.close) / 3) * c.volume, 0) / totalVolume
    : null;
  if (vwapProxy === null || !Number.isFinite(vwapProxy) || vwapProxy <= 0) {
    return noTrade("vwap_proxy_unavailable", "An OHLCV-weighted VWAP proxy could not be computed.");
  }
  const previous = sorted[sorted.length - 2];
  const breakoutConfirmed = previous.close > openingRangeHigh && last.close > openingRangeHigh;
  const trendConfirmed = ema9 > ema20 && last.close > ema9;
  const aboveVwapProxy = last.close > vwapProxy;
  const volumeConfirmed = latestVolumeRatio >= 1.30;
  const extensionPct = ((last.close / vwapProxy) - 1) * 100;
  const notChasing = extensionPct <= 2.0;
  const checks = [
    { name: "Two consecutive completed closes above 15-minute opening-range high", passed: breakoutConfirmed },
    { name: "EMA(9) above EMA(20), close above EMA(9)", passed: trendConfirmed },
    { name: "Close above session VWAP proxy", passed: aboveVwapProxy },
    { name: "Latest-bar volume at least 1.30x prior 20-bar median", passed: volumeConfirmed },
    { name: "Close no more than 2.0% above VWAP proxy", passed: notChasing },
  ];
  const passed = checks.filter((x) => x.passed).length;
  return {
    engine: "athena_intraday_entry_confirmation_v1",
    status: checks.every((x) => x.passed) ? "confirmed_price_action_setup" : breakoutConfirmed ? "breakout_watch" : "no_trade",
    entryConfirmation: checks.every((x) => x.passed),
    paperTradeApproval: false,
    confirmationChecksPassed: passed,
    confirmationChecksTotal: checks.length,
    scoreMeaning: "Rule checks passed; this is not a probability, expected return or profit guarantee.",
    asOf: nowDate.toISOString(),
    providerTimestamp: last.timestamp,
    candles: { intervalMinutes: 5, completed: sorted.length, latestAgeMinutes: Math.round(ageMinutes * 100) / 100 },
    indicators: {
      lastClose: last.close, openingRangeHigh,
      ema9: Math.round(ema9 * 100) / 100, ema20: Math.round(ema20 * 100) / 100,
      vwapProxy: Math.round(vwapProxy * 100) / 100,
      vwapProxyExtensionPct: Math.round(extensionPct * 100) / 100,
      latestVolumeVsPrior20BarMedian: Math.round(latestVolumeRatio * 100) / 100,
    },
    checks,
    limitations: [
      "VWAP is an OHLCV typical-price proxy, not exchange trade-by-trade VWAP.",
      "This checks price action only; it does not validate spread, depth, impact, price bands, surveillance, stops or risk sizing.",
      "A confirmed price-action setup is not an order instruction or paper-trade approval.",
      "Official NSE trading-day/calendar validation remains a separate prerequisite.",
    ],
  };
}

export async function fetchIntradayEntrySnapshot(candidate, {
  env = process.env, fetchImpl = globalThis.fetch, now = new Date(),
} = {}) {
  const symbol = String(candidate?.symbol || "").toUpperCase();
  if (!validCandidate(candidate)) {
    return noTrade("invalid_or_ineligible_instrument", "Intraday candles are restricted to verified main-board EQ Small/Mid-cap candidates with a valid ISIN.", { symbol });
  }
  const provider = String(env.ATHENA_INTRADAY_PROVIDER || "disabled").toLowerCase();
  if (provider !== "upstox_v3") {
    return noTrade("provider_not_configured", "No authorised 5-minute candle provider is configured. NSE CM MCP snapshots are not candles and are not used as a fallback.", {
      symbol, provider: "none", configurationRequired: ["ATHENA_INTRADAY_PROVIDER=upstox_v3", "UPSTOX_ACCESS_TOKEN"],
    });
  }
  const token = String(env.UPSTOX_ACCESS_TOKEN || "").trim();
  if (!token) {
    return noTrade("provider_credentials_missing", "Upstox V3 is selected, but the server-side access token is missing.", {
      symbol, provider: PROVIDER_NAME, configurationRequired: ["UPSTOX_ACCESS_TOKEN"],
    });
  }
  if (typeof fetchImpl !== "function") {
    return noTrade("http_client_unavailable", "The server runtime does not expose fetch().", { symbol, provider: PROVIDER_NAME });
  }
  const instrumentKey = "NSE_EQ|" + String(candidate.isin).toUpperCase();
  const url = "https://api.upstox.com/v3/historical-candle/intraday/" +
    encodeURIComponent(instrumentKey) + "/minutes/5";
  let response;
  try {
    response = await fetchImpl(url, {
      method: "GET",
      headers: { Accept: "application/json", Authorization: "Bearer " + token },
      signal: typeof AbortSignal !== "undefined" && AbortSignal.timeout ? AbortSignal.timeout(10_000) : undefined,
    });
  } catch (error) {
    return noTrade("provider_request_failed", error instanceof Error ? error.message : "Provider request failed.", { symbol, provider: PROVIDER_NAME });
  }
  if (!response?.ok) {
    return noTrade("provider_http_error", "Upstox returned HTTP " + String(response?.status ?? "unknown") + ".", { symbol, provider: PROVIDER_NAME });
  }
  let payload;
  try { payload = await response.json(); }
  catch { return noTrade("provider_invalid_json", "Upstox response was not valid JSON.", { symbol, provider: PROVIDER_NAME }); }
  let candles;
  try { candles = normaliseUpstoxCandles(payload, { now }); }
  catch (error) {
    return noTrade("candle_validation_failed", error instanceof Error ? error.message : "Candle validation failed.", { symbol, provider: PROVIDER_NAME });
  }
  const evaluated = evaluateIntradayEntry(candles, { now });
  return {
    ...evaluated, symbol, provider: PROVIDER_NAME, instrumentKey,
    sourceTimestamp: candles.length ? candles[candles.length - 1].timestamp : null,
    receivedAt: new Date().toISOString(), dataPersistence: "not_persisted",
    paperTradeApproval: false, candles,
  };
}
