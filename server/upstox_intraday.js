import { gunzipSync } from "node:zlib";

const INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz";
const API_BASE = "https://api.upstox.com";
const EQUITY_TYPES = new Set(["EQ", "BE", "BZ", "SM", "ST", "SZ"]);
const SYMBOL_RE = /^[A-Z0-9&.-]{1,30}$/;
const ISIN_RE = /^INE[A-Z0-9]{9}$/;
const INTERVALS = new Set([1, 2, 3, 5, 10, 15, 30]);

let instrumentCache = null;
let instrumentCacheAt = 0;
let instrumentLoadPromise = null;
const INSTRUMENT_CACHE_TTL_MS = 12 * 60 * 60 * 1000;

function finite(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function indiaDate(now) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

function parseInstrumentFile(buffer) {
  let text;
  try {
    text = gunzipSync(buffer).toString("utf8");
  } catch {
    text = buffer.toString("utf8");
  }
  let payload;
  try {
    payload = JSON.parse(text);
  } catch {
    throw new Error("Upstox NSE instrument master was not valid JSON or gzip JSON.");
  }
  const rows = Array.isArray(payload) ? payload :
    Array.isArray(payload?.data) ? payload.data : null;
  if (!rows) throw new Error("Upstox NSE instrument master did not contain an instrument array.");
  return rows.map((row) => {
    const symbol = String(row?.trading_symbol || "").trim().toUpperCase();
    const instrumentKey = String(row?.instrument_key || "").trim();
    const series = String(row?.instrument_type || "").trim().toUpperCase();
    const segment = String(row?.segment || "").trim().toUpperCase();
    const isin = String(row?.isin || "").trim().toUpperCase();
    if (segment !== "NSE_EQ" || row?.exchange !== "NSE" ||
        !EQUITY_TYPES.has(series) || !SYMBOL_RE.test(symbol) ||
        !instrumentKey.startsWith("NSE_EQ|") ||
        !ISIN_RE.test(isin) || instrumentKey !== "NSE_EQ|" + isin) return null;
    return {
      symbol,
      series,
      isin,
      instrumentKey,
      name: String(row?.name || row?.short_name || symbol).trim(),
      shortName: String(row?.short_name || "").trim() || null,
      securityType: String(row?.security_type || "").trim() || null,
    };
  }).filter(Boolean);
}

async function loadNseInstruments({ fetchImpl = globalThis.fetch, now = new Date(), forceRefresh = false } = {}) {
  if (typeof fetchImpl !== "function") throw new TypeError("A fetch implementation is required.");
  const nowMs = now instanceof Date ? now.getTime() : new Date(now).getTime();
  if (!Number.isFinite(nowMs)) throw new TypeError("A valid timestamp is required.");
  if (!forceRefresh && instrumentCache && nowMs - instrumentCacheAt < INSTRUMENT_CACHE_TTL_MS) {
    return instrumentCache;
  }
  if (instrumentLoadPromise) return instrumentLoadPromise;

  instrumentLoadPromise = (async () => {
    const response = await fetchImpl(INSTRUMENTS_URL, {
      method: "GET",
      headers: { Accept: "application/gzip, application/json" },
    });
    if (!response.ok) throw new Error("Upstox instrument master returned HTTP " + response.status + ".");
    const buffer = Buffer.from(await response.arrayBuffer());
    if (!buffer.length || buffer.length > 100 * 1024 * 1024) {
      throw new Error("Upstox instrument master is empty or exceeds the 100 MB safety limit.");
    }
    const instruments = parseInstrumentFile(buffer);
    if (!instruments.length) throw new Error("Upstox instrument master contains no supported NSE equity instruments.");
    instrumentCache = instruments;
    instrumentCacheAt = nowMs;
    return instruments;
  })().finally(() => {
    instrumentLoadPromise = null;
  });
  return instrumentLoadPromise;
}

export async function searchUpstoxNseEquities(query, {
  series = null,
  fetchImpl = globalThis.fetch,
  now = new Date(),
  forceRefresh = false,
  limit = 15,
} = {}) {
  const needle = String(query || "").trim().toUpperCase();
  if (needle.length < 2 || !/^[A-Z0-9&. -]{2,40}$/.test(needle)) {
    throw new TypeError("Enter at least two letters or numbers from an NSE stock symbol or company name.");
  }
  const selectedSeries = series ? String(series).trim().toUpperCase() : null;
  if (selectedSeries && !EQUITY_TYPES.has(selectedSeries)) {
    throw new TypeError("Unsupported NSE equity series.");
  }
  const rows = await loadNseInstruments({ fetchImpl, now, forceRefresh });
  const matches = rows.filter((row) =>
    (!selectedSeries || row.series === selectedSeries) &&
    (row.symbol.includes(needle) || row.name.toUpperCase().includes(needle) ||
      (row.shortName && row.shortName.toUpperCase().includes(needle)))
  );
  matches.sort((a, b) =>
    Number(b.symbol === needle) - Number(a.symbol === needle) ||
    Number(a.series !== "EQ") - Number(b.series !== "EQ") ||
    a.symbol.localeCompare(b.symbol)
  );
  return matches.slice(0, Math.max(1, Math.min(25, Number(limit) || 15)));
}

export async function resolveUpstoxNseEquity(symbol, {
  series = "EQ",
  fetchImpl = globalThis.fetch,
  now = new Date(),
} = {}) {
  const ticker = String(symbol || "").trim().toUpperCase();
  const selectedSeries = String(series || "EQ").trim().toUpperCase();
  if (!SYMBOL_RE.test(ticker)) throw new TypeError("A valid NSE trading symbol is required.");
  if (!EQUITY_TYPES.has(selectedSeries)) throw new TypeError("Unsupported NSE equity series.");
  const rows = await loadNseInstruments({ fetchImpl, now });
  const matches = rows.filter((row) => row.symbol === ticker && row.series === selectedSeries);
  if (matches.length !== 1) {
    if (!matches.length) throw new Error("No unique active Upstox NSE " + selectedSeries + " instrument was found for " + ticker + ".");
    throw new Error("Multiple Upstox NSE instrument keys matched " + ticker + ". Refine the stock series.");
  }
  return matches[0];
}

function normalizeCandles(rows, timeframe) {
  if (!Array.isArray(rows)) throw new Error("Upstox candle response did not contain a candle array.");
  const candles = rows.map((row) => {
    if (!Array.isArray(row) || row.length < 6) return null;
    const stamp = Date.parse(String(row[0] || ""));
    const open = finite(row[1]);
    const high = finite(row[2]);
    const low = finite(row[3]);
    const close = finite(row[4]);
    const volume = finite(row[5]);
    if (!Number.isFinite(stamp) || [open, high, low, close, volume].some((value) => value === null) ||
        [open, high, low, close].some((value) => value <= 0) || volume < 0 ||
        high < Math.max(open, close, low) || low > Math.min(open, close, high)) return null;
    const date = new Date(stamp);
    const timeLabel = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(date);
    const sessionDate = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(date);
    return {
      date: timeframe === "1D" ? sessionDate : timeLabel,
      sessionDate,
      timestamp: date.toISOString(),
      open, high, low, close, volume,
      interval: timeframe,
      complete: true,
      openInterest: finite(row[6]),
    };
  }).filter(Boolean);
  candles.sort((a, b) => a.timestamp.localeCompare(b.timestamp));
  const unique = [];
  const seen = new Set();
  for (const candle of candles) {
    if (seen.has(candle.timestamp)) continue;
    seen.add(candle.timestamp);
    unique.push(candle);
  }
  if (timeframe !== "1D" && unique.length) {
    // The latest V3 interval can still be forming during the session.
    unique[unique.length - 1].complete = null;
    unique[unique.length - 1].barStatus = "potentially_in_progress";
  }
  return unique;
}

async function requestCandles(url, token, fetchImpl, timeframe) {
  const accessToken = String(token || "").trim();
  if (!accessToken) throw new Error("UPSTOX_ANALYTICS_TOKEN is not configured on Render.");
  if (typeof fetchImpl !== "function") throw new TypeError("A fetch implementation is required.");
  const response = await fetchImpl(url, {
    method: "GET",
    headers: {
      Accept: "application/json",
      Authorization: "Bearer " + accessToken,
    },
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("Upstox candle response was not valid JSON.");
  }
  if (!response.ok || payload?.status !== "success" || !Array.isArray(payload?.data?.candles)) {
    const message = payload?.errors?.[0]?.message || payload?.message || "Upstox candle request failed.";
    throw new Error("Upstox candle API: " + String(message).slice(0, 240));
  }
  const candles = normalizeCandles(payload.data.candles, timeframe);
  if (!candles.length) throw new Error("Upstox returned no valid " + timeframe + " candles for this instrument.");
  return candles;
}

export async function fetchUpstoxIntradayCandles({
  token,
  instrumentKey,
  interval = 1,
  fetchImpl = globalThis.fetch,
  now = new Date(),
} = {}) {
  const key = String(instrumentKey || "").trim();
  const minutes = Number(interval);
  if (!/^NSE_EQ\|INE[A-Z0-9]{9}$/.test(key)) throw new TypeError("A verified NSE equity instrument key is required.");
  if (!INTERVALS.has(minutes)) throw new TypeError("Unsupported intraday interval. Choose 1, 2, 3, 5, 10, 15 or 30 minutes.");
  const url = new URL(
    "/v3/historical-candle/intraday/" + encodeURIComponent(key) + "/minutes/" + minutes,
    API_BASE,
  );
  const candles = await requestCandles(url.toString(), token, fetchImpl, minutes + "m");
  const latest = candles[candles.length - 1];
  return {
    status: "connected",
    source: "Upstox Intraday Candle Data V3",
    dataMode: "current_session_intraday_ohlcv",
    timeframe: minutes + "m",
    intervalMinutes: minutes,
    capturedAt: (now instanceof Date ? now : new Date(now)).toISOString(),
    sourceTimestamp: latest.timestamp,
    sessionDate: latest.sessionDate,
    candleCount: candles.length,
    candles,
    limitations: [
      "Intraday V3 returns the current trading session, not a multi-day intraday history window.",
      "These are time-bucketed OHLCV candles, not tick-by-tick events or a live order book.",
      "The dashboard refreshes the selected chart once per minute; the newest candle can be incomplete until its interval closes.",
      "No fallback source is substituted when Upstox intraday data is unavailable.",
    ],
  };
}

export async function fetchUpstoxDailyCandles({
  token,
  instrumentKey,
  fetchImpl = globalThis.fetch,
  now = new Date(),
  lookbackDays = 180,
} = {}) {
  const key = String(instrumentKey || "").trim();
  if (!/^NSE_EQ\|INE[A-Z0-9]{9}$/.test(key)) throw new TypeError("A verified NSE equity instrument key is required.");
  const current = now instanceof Date ? now : new Date(now);
  if (!Number.isFinite(current.getTime())) throw new TypeError("A valid timestamp is required.");
  const toDate = indiaDate(current);
  const from = new Date(current.getTime() - Math.max(30, Math.min(3650, Number(lookbackDays) || 180)) * 86400000);
  const fromDate = indiaDate(from);
  const url = new URL(
    "/v3/historical-candle/" + encodeURIComponent(key) + "/days/1/" + toDate + "/" + fromDate,
    API_BASE,
  );
  const candles = await requestCandles(url.toString(), token, fetchImpl, "1D");
  return {
    status: "connected",
    source: "Upstox Historical Candle Data V3",
    dataMode: "historical_daily_ohlcv",
    timeframe: "1D",
    capturedAt: current.toISOString(),
    sourceTimestamp: candles[candles.length - 1].timestamp,
    sessionDate: candles[candles.length - 1].sessionDate,
    candleCount: candles.length,
    candles,
    limitations: [
      "Daily bars are returned by the Upstox historical-candle V3 API.",
      "Prices are as published by the provider; corporate-action adjustment status is not independently verified by this endpoint.",
    ],
  };
}
