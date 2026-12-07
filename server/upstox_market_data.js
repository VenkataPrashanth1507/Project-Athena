const API_BASE = "https://api.upstox.com";
export const UPSTOX_QUOTE_BATCH_SIZE = 500;
const MAX_QUOTE_AGE_SECONDS = 120;
const ELIGIBLE_CLASSES = new Set(["Small Cap", "Mid Cap"]);
const ISIN_RE = /^INE[A-Z0-9]{9}$/;
const SYMBOL_RE = /^[A-Z0-9&.-]{1,30}$/;

function finite(value) {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function chunks(rows, size) {
  const out = [];
  for (let i = 0; i < rows.length; i += size) out.push(rows.slice(i, i + size));
  return out;
}

function toEpochMs(value) {
  if (value === null || value === undefined || value === "") return null;
  if (typeof value === "number" || /^\d+(?:\.\d+)?$/.test(String(value).trim())) {
    const number = Number(value);
    if (!Number.isFinite(number) || number <= 0) return null;
    return number >= 1e12 ? number : number * 1000;
  }

  const raw = String(value).trim();
  const localMarketTimestamp = raw.match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:\.(\d+))?$/);
  const parseable = localMarketTimestamp
    ? raw.replace(" ", "T") + "+05:30"
    : raw;
  const parsed = Date.parse(parseable);
  return Number.isFinite(parsed) ? parsed : null;
}

function quoteTimestamp(quote) {
  const raw = quote?.timestamp ?? null;
  const epoch = toEpochMs(raw);
  return {
    raw: raw === null ? null : String(raw),
    epoch,
    iso: epoch === null ? null : new Date(epoch).toISOString(),
  };
}

function lastTradeTimestamp(quote) {
  const raw = quote?.last_trade_time ?? null;
  const epoch = toEpochMs(raw);
  return {
    raw: raw === null ? null : String(raw),
    epoch,
    iso: epoch === null ? null : new Date(epoch).toISOString(),
  };
}

function sumDepth(levels) {
  if (!Array.isArray(levels)) return null;
  const values = levels.slice(0, 5).map((level) => finite(level?.quantity)).filter((x) => x !== null && x >= 0);
  return values.length ? values.reduce((sum, value) => sum + value, 0) : null;
}

function normalizeDepthLevels(levels) {
  if (!Array.isArray(levels) || !levels.length) return null;
  const normalized = [];
  for (const level of levels.slice(0, 5)) {
    const price = finite(level?.price);
    const quantity = finite(level?.quantity);
    if (price === null || quantity === null || price <= 0 || quantity < 0) return null;
    normalized.push({ price, quantity });
  }
  return normalized.length ? normalized : null;
}

function depthValue(levels) {
  return Array.isArray(levels)
    ? levels.reduce((sum, level) => sum + level.price * level.quantity, 0)
    : null;
}

function normalizeQuote(instrumentKey, candidate, quote, capturedAtMs) {
  if (!quote || typeof quote !== "object" || Array.isArray(quote)) return null;
  const providerKey = String(quote.instrument_token || instrumentKey).trim();
  if (providerKey !== instrumentKey) return null;

  const symbol = candidate.symbol;
  const last = finite(quote.last_price);
  const ohlc = quote.ohlc && typeof quote.ohlc === "object" ? quote.ohlc : {};
  const previousClose = finite(ohlc.close);
  const high = finite(ohlc.high);
  const low = finite(ohlc.low);
  const open = finite(ohlc.open);
  const netChange = finite(quote.net_change);
  const changePct = last !== null && previousClose !== null && previousClose > 0
    ? ((last - previousClose) / previousClose) * 100
    : netChange !== null && previousClose !== null && previousClose > 0
      ? (netChange / previousClose) * 100
      : null;

  const depth = quote.depth && typeof quote.depth === "object" ? quote.depth : {};
  const bids = Array.isArray(depth.buy) ? depth.buy.slice(0, 5) : [];
  const asks = Array.isArray(depth.sell) ? depth.sell.slice(0, 5) : [];
  const bestBid = finite(bids[0]?.price);
  const bestAsk = finite(asks[0]?.price);
  const mid = bestBid !== null && bestAsk !== null && bestBid > 0 && bestAsk > 0
    ? (bestBid + bestAsk) / 2
    : null;
  const spread = bestBid !== null && bestAsk !== null && bestAsk > bestBid
    ? bestAsk - bestBid
    : null;
  const spreadPct = spread !== null && mid > 0 ? (spread / mid) * 100 : null;
  const bidDepthQty5 = sumDepth(bids);
  const askDepthQty5 = sumDepth(asks);
  const bidLevels5 = normalizeDepthLevels(bids);
  const askLevels5 = normalizeDepthLevels(asks);
  const bidDepthValue5 = depthValue(bidLevels5);
  const askDepthValue5 = depthValue(askLevels5);
  const depthTotal = bidDepthQty5 !== null && askDepthQty5 !== null
    ? bidDepthQty5 + askDepthQty5
    : null;
  const depthImbalance = depthTotal > 0
    ? (bidDepthQty5 - askDepthQty5) / depthTotal
    : null;

  const timestamp = quoteTimestamp(quote);
  const lastTrade = lastTradeTimestamp(quote);
  const quoteAgeSeconds = timestamp.epoch === null
    ? null
    : (capturedAtMs - timestamp.epoch) / 1000;
  const lastTradeAgeSeconds = lastTrade.epoch === null
    ? null
    : (capturedAtMs - lastTrade.epoch) / 1000;
  const quoteFresh = quoteAgeSeconds !== null &&
    quoteAgeSeconds >= -30 &&
    quoteAgeSeconds <= MAX_QUOTE_AGE_SECONDS;
  const lastTradeFresh = lastTradeAgeSeconds !== null &&
    lastTradeAgeSeconds >= -30 &&
    lastTradeAgeSeconds <= MAX_QUOTE_AGE_SECONDS;
  const twoSidedBook = bestBid !== null && bestAsk !== null &&
    bestBid > 0 && bestAsk > bestBid;
  const marketDataUsable = last !== null && last > 0 &&
    quoteFresh && lastTradeFresh && twoSidedBook;

  return {
    symbol,
    providerSymbol: quote.symbol || null,
    instrumentKey,
    isin: candidate.isin,
    marketCapClass: candidate.marketCapClass,
    radarScore: candidate.radarScore,
    last,
    previousClose,
    open,
    high,
    low,
    changePct,
    volume: finite(quote.volume),
    averagePrice: finite(quote.average_price),
    bestBid,
    bestAsk,
    spread,
    spreadPct,
    bidDepthQty5,
    askDepthQty5,
    bidDepthValue5,
    askDepthValue5,
    bidLevels5,
    askLevels5,
    depthImbalance,
    totalBuyQuantity: finite(quote.total_buy_quantity),
    totalSellQuantity: finite(quote.total_sell_quantity),
    upperCircuitLimit: finite(quote.upper_circuit_limit),
    lowerCircuitLimit: finite(quote.lower_circuit_limit),
    sourceTimestampRaw: timestamp.raw,
    timestamp: timestamp.iso,
    lastTradeTimestampRaw: lastTrade.raw,
    lastTradeTimestamp: lastTrade.iso,
    quoteAgeSeconds: quoteAgeSeconds === null ? null : Math.max(0, quoteAgeSeconds),
    lastTradeAgeSeconds: lastTradeAgeSeconds === null ? null : Math.max(0, lastTradeAgeSeconds),
    quoteFresh,
    lastTradeFresh,
    twoSidedBook,
    marketDataUsable,
    marketDataStatus: marketDataUsable
      ? "fresh_quote_recent_trade_two_sided_book"
      : !quoteFresh
        ? "quote_snapshot_stale_or_timestamp_missing"
        : !lastTradeFresh
          ? "last_trade_stale_or_timestamp_missing"
          : "two_sided_book_unavailable",
    receivedAt: new Date(capturedAtMs).toISOString(),
  };
}

export function selectUpstoxEligibleUniverse(radarRows, symbolMap, isinMap) {
  if (!Array.isArray(radarRows) || !symbolMap || !isinMap) {
    throw new TypeError("Radar rows and verified AMFI symbol/ISIN maps are required");
  }
  const unique = new Map();
  for (const row of radarRows) {
    const symbol = String(row?.symbol || "").trim().toUpperCase();
    const isin = String(row?.isin || "").trim().toUpperCase();
    const marketCapClass = String(row?.marketCapClass || "");
    const series = String(row?.series || "").trim().toUpperCase();
    if (!SYMBOL_RE.test(symbol) || !ISIN_RE.test(isin) ||
        series !== "EQ" || row?.assetClass !== "Equity" ||
        !ELIGIBLE_CLASSES.has(marketCapClass) ||
        symbolMap[symbol] !== marketCapClass ||
        isinMap[isin] !== marketCapClass) continue;

    const instrumentKey = "NSE_EQ|" + isin;
    if (unique.has(instrumentKey)) continue;
    unique.set(instrumentKey, {
      symbol,
      isin,
      series: "EQ",
      assetClass: "Equity",
      marketCapClass,
      instrumentKey,
      radarScore: finite(row.score),
    });
  }
  return [...unique.values()].sort((a, b) => a.symbol.localeCompare(b.symbol));
}

async function fetchBatch(instrumentKeys, token, fetchImpl) {
  const url = new URL("/v2/market-quote/quotes", API_BASE);
  url.searchParams.set("instrument_key", instrumentKeys.join(","));
  const response = await fetchImpl(url.toString(), {
    method: "GET",
    headers: {
      Accept: "application/json",
      Authorization: "Bearer " + token,
    },
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("Upstox quote response was not valid JSON");
  }
  if (!response.ok || payload?.status !== "success" || !payload?.data || typeof payload.data !== "object") {
    const message = payload?.errors?.[0]?.message || payload?.message || "Upstox quote request failed";
    throw new Error("Upstox quote API: " + String(message).slice(0, 240));
  }
  return payload.data;
}

export async function fetchUpstoxLiveSnapshot({
  token,
  candidates,
  fetchImpl = globalThis.fetch,
  now = new Date(),
}) {
  const accessToken = String(token || "").trim();
  if (!accessToken) throw new Error("UPSTOX_ANALYTICS_TOKEN is not configured");
  if (typeof fetchImpl !== "function") throw new TypeError("A fetch implementation is required");
  if (!Array.isArray(candidates)) throw new TypeError("A verified candidate array is required");

  const capturedAtMs = now instanceof Date ? now.getTime() : new Date(now).getTime();
  if (!Number.isFinite(capturedAtMs)) throw new TypeError("A valid snapshot timestamp is required");
  const unique = [...new Map(candidates.filter((row) =>
    row && row.instrumentKey === "NSE_EQ|" + row.isin &&
    ISIN_RE.test(String(row.isin || "")) &&
    ELIGIBLE_CLASSES.has(row.marketCapClass) &&
    row.series === "EQ"
  ).map((row) => [row.instrumentKey, row])).values()];

  if (!unique.length) {
    return {
      status: "data_unavailable",
      connected: false,
      source: "Upstox Full Market Quote API v2",
      feedMode: "live_snapshot",
      capturedAt: new Date(capturedAtMs).toISOString(),
      asOf: null,
      candidateCount: 0,
      quotesReceived: 0,
      quotes: [],
      error: "No verified Small/Mid-cap main-board EQ instruments passed the identity gate.",
    };
  }

  const byKey = new Map(unique.map((row) => [row.instrumentKey, row]));
  const batches = chunks(unique.map((row) => row.instrumentKey), UPSTOX_QUOTE_BATCH_SIZE);
  const results = await Promise.all(batches.map(async (batch, index) => {
    try {
      const data = await fetchBatch(batch, accessToken, fetchImpl);
      return { index, data, error: null };
    } catch (error) {
      return { index, data: null, error: error instanceof Error ? error.message : String(error) };
    }
  }));

  const quoteByKey = new Map();
  const batchErrors = [];
  for (const result of results) {
    if (result.error) {
      batchErrors.push({ batch: result.index + 1, error: result.error });
      continue;
    }
    for (const quote of Object.values(result.data || {})) {
      // Upstox's response object key is a display symbol (e.g. NSE_EQ:NHPC).
      // The stable ISIN-backed instrument key is inside quote.instrument_token.
      const instrumentKey = String(quote?.instrument_token || "").trim();
      const candidate = byKey.get(instrumentKey);
      if (!candidate) continue;
      const normalized = normalizeQuote(instrumentKey, candidate, quote, capturedAtMs);
      if (normalized) quoteByKey.set(instrumentKey, normalized);
    }
  }

  const quotes = [...quoteByKey.values()].sort((a, b) =>
    (b.radarScore ?? -Infinity) - (a.radarScore ?? -Infinity) ||
    a.symbol.localeCompare(b.symbol)
  );
  const sourceTimes = quotes.map((row) => row.timestamp).filter(Boolean).sort();
  const newestQuoteTimestamp = sourceTimes.length ? sourceTimes[sourceTimes.length - 1] : null;
  const successfulBatches = results.length - batchErrors.length;
  const status = batchErrors.length
    ? quotes.length ? "partial" : "data_unavailable"
    : quotes.length ? "connected" : "data_unavailable";
  const freshQuotes = quotes.filter((row) => row.quoteFresh).length;
  const depthQuotes = quotes.filter((row) => row.twoSidedBook).length;
  const usableQuotes = quotes.filter((row) => row.marketDataUsable).length;

  return {
    status,
    connected: status === "connected",
    source: "Upstox Full Market Quote API v2",
    feedMode: "live_snapshot",
    capturedAt: new Date(capturedAtMs).toISOString(),
    asOf: newestQuoteTimestamp,
    candidateCount: unique.length,
    quotesReceived: quotes.length,
    quoteCoveragePct: Number((quotes.length / unique.length * 100).toFixed(2)),
    freshQuoteCount: freshQuotes,
    twoSidedDepthCount: depthQuotes,
    marketDataUsableCount: usableQuotes,
    batchCount: batches.length,
    successfulBatches,
    failedBatches: batchErrors,
    quotes,
    limitations: [
      "This is a request-time REST market quote snapshot, not a tick-by-tick WebSocket stream.",
      "Quote freshness uses Upstox last-trade/source timestamps; missing or stale timestamps do not pass the market-data usability check.",
      "Top-five depth is an observation, not a guaranteed fill or market-impact estimate.",
      "Upstox private-use data must not be displayed or redistributed to other users.",
      "A usable market-data observation is not an executable-trade approval.",
    ],
  };
}


/**
 * Fetch the current Upstox quote snapshot for explicitly selected private
 * Watchlist instruments. Unlike the Radar snapshot, this path deliberately
 * does not impose the AMFI Small/Mid-cap discovery-universe filter.
 */
export async function fetchUpstoxWatchlistSnapshot({
  token,
  instruments,
  fetchImpl = globalThis.fetch,
  now = new Date(),
} = {}) {
  const accessToken = String(token || "").trim();
  if (!accessToken) throw new Error("UPSTOX_ANALYTICS_TOKEN is not configured");
  if (typeof fetchImpl !== "function") throw new TypeError("A fetch implementation is required");
  if (!Array.isArray(instruments)) throw new TypeError("A Watchlist instrument array is required");

  const capturedAtMs = now instanceof Date ? now.getTime() : new Date(now).getTime();
  if (!Number.isFinite(capturedAtMs)) throw new TypeError("A valid snapshot timestamp is required");
  const unique = [...new Map(instruments.filter((row) => {
    const key = String(row?.instrumentKey || "");
    const isin = String(row?.isin || "");
    return row && row.series && key === "NSE_EQ|" + isin && ISIN_RE.test(isin) &&
      SYMBOL_RE.test(String(row.symbol || ""));
  }).map((row) => [row.instrumentKey, row])).values()];

  if (!unique.length) {
    return {
      status: "data_unavailable",
      source: "Upstox Full Market Quote API v2",
      capturedAt: new Date(capturedAtMs).toISOString(),
      quoteCount: 0,
      quotes: [],
      failures: [],
      error: "No verified NSE equity instrument keys were supplied.",
    };
  }

  const byKey = new Map(unique.map((row) => [row.instrumentKey, row]));
  const batches = chunks(unique.map((row) => row.instrumentKey), UPSTOX_QUOTE_BATCH_SIZE);
  const results = await Promise.all(batches.map(async (batch, index) => {
    try {
      const data = await fetchBatch(batch, accessToken, fetchImpl);
      return { index, data, error: null };
    } catch (error) {
      return { index, data: null, error: error instanceof Error ? error.message : String(error) };
    }
  }));

  const quoteByKey = new Map();
  const failures = [];
  for (const result of results) {
    if (result.error) {
      failures.push({ batch: result.index + 1, error: result.error });
      continue;
    }
    for (const quote of Object.values(result.data || {})) {
      const instrumentKey = String(quote?.instrument_token || "").trim();
      const instrument = byKey.get(instrumentKey);
      if (!instrument) continue;
      const normalized = normalizeQuote(instrumentKey, {
        ...instrument,
        marketCapClass: "Private Watchlist",
        radarScore: null,
      }, quote, capturedAtMs);
      if (normalized) quoteByKey.set(instrumentKey, normalized);
    }
  }

  const quotes = [...quoteByKey.values()].sort((a, b) => a.symbol.localeCompare(b.symbol));
  return {
    status: failures.length ? (quotes.length ? "partial" : "data_unavailable")
      : quotes.length ? "connected" : "data_unavailable",
    source: "Upstox Full Market Quote API v2",
    feedMode: "request_time_quote_snapshot",
    capturedAt: new Date(capturedAtMs).toISOString(),
    requestedCount: unique.length,
    quoteCount: quotes.length,
    quoteCoveragePct: Number((quotes.length / unique.length * 100).toFixed(2)),
    quotes,
    failures,
    limitations: [
      "A request-time REST quote snapshot, not a tick-by-tick stream.",
      "Freshness is determined from Upstox source and last-trade timestamps.",
      "Market data is for the account holder's own private use only.",
    ],
  };
}
