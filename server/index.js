import http from "node:http";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { timingSafeEqual } from "node:crypto";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { mapMover } from "./normalizers.js";
import { fetchCmMarketSnapshot, fetchCmWatchlistQuotes } from "./cm_market.js";
import { fetchNseDailyHistory } from "./nse_bhavcopy.js";
import { selectForecastResearchCandidates, buildFreeResearchSnapshot, buildNativeFocusForecast } from "./live_predictions.js";
import { fetchUpstoxLiveSnapshot, fetchUpstoxWatchlistSnapshot, selectUpstoxEligibleUniverse } from "./upstox_market_data.js";
import { buildUpstoxObservation, evaluateTradeFilterUniverse } from "./trade_filter.js";
import { buildWatchlistPerformance, isAfterNseClose } from "./watchlist_performance.js";
import { fetchCompanyNewsForSession } from "./watchlist_news.js";
import { analyzeCandlesticks, candlesThroughDate } from "./technical_analysis.js";
import {
  fetchUpstoxDailyCandles,
  fetchUpstoxIntradayCandles,
  resolveUpstoxNseEquity,
  searchUpstoxNseEquities,
} from "./upstox_intraday.js";
import {
  ensureWatchlistSchema,
  listWatchlistItems,
  mergeWatchlistItems,
  replaceWatchlistItems,
  removeWatchlistItem,
  getLatestWatchlistEodReview,
  getWatchlistDatabaseStatus,
  startWatchlistJobRun,
  finishWatchlistJobRun,
  saveWatchlistEodReview,
} from "./watchlist_store.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const DASHBOARD_DIR = path.join(ROOT, "dashboard");
const PORT = Number(process.env.PORT || 3000);
const NSE_MCP_URL = "https://mcp.nseindia.in/cmmkt/mcp";
const NSE_BHAVCOPY_MCP_URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp";
const CACHE_TTL_MS = 60_000;
const CM_MARKET_CACHE_TTL_MS = 120_000;
const MAX_QUOTE_ROWS = 100;
const UPSTOX_LIVE_CACHE_TTL_MS = 60_000;

let nseClientPromise = null;
let nseBhavcopyClientPromise = null;
let snapshotCache = null;
let snapshotCacheAt = 0;
let inFlight = null;
let universePromise = null;
let cmMarketCache = null;
let cmMarketCacheAt = 0;
let cmMarketInFlight = null;
let freeResearchCache = null;
let freeResearchCacheAt = 0;
let freeResearchCacheKey = null;
const freeResearchInFlight = new Map();
const FREE_RESEARCH_CACHE_TTL_MS = 45_000;
const NSE_DAILY_HISTORY_CACHE_TTL_MS = 6 * 60 * 60_000;
const NSE_PROVIDER_HEALTH_CACHE_TTL_MS = 30_000;
let nseProviderHealthCache = null;
let nseProviderHealthCacheAt = 0;
let nseProviderHealthInFlight = null;

const nseDailyHistoryCache = new Map();
const nseDailyHistoryInFlight = new Map();
let upstoxLiveCache = null;
let upstoxLiveCacheAt = 0;
let upstoxLiveInFlight = null;
let tradeFilterLiveCache = null;
let tradeFilterLiveCacheAt = 0;
let tradeFilterLiveInFlight = null;
const TRADE_FILTER_LIVE_CACHE_TTL_MS = 20_000;
const UPSTOX_CANDLE_CACHE_TTL_MS = 45_000;
const UPSTOX_DAILY_CANDLE_CACHE_TTL_MS = 6 * 60 * 60_000;
const upstoxCandleCache = new Map();
const upstoxCandleInFlight = new Map();

function safeEqual(a, b) {
  const left = Buffer.from(String(a));
  const right = Buffer.from(String(b));
  return left.length === right.length && timingSafeEqual(left, right);
}

function authorized(req) {
  const password = process.env.ATHENA_DASHBOARD_PASSWORD;
  if (!password) return { ok: false, setupRequired: true };

  const header = req.headers.authorization || "";
  if (!header.startsWith("Basic ")) return { ok: false, setupRequired: false };

  try {
    const decoded = Buffer.from(header.slice(6), "base64").toString("utf8");
    const separator = decoded.indexOf(":");
    if (separator < 0) return { ok: false, setupRequired: false };
    return { ok: safeEqual(decoded.slice(separator + 1), password), setupRequired: false };
  } catch {
    return { ok: false, setupRequired: false };
  }
}

function send(res, status, body, headers = {}) {
  res.writeHead(status, {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    ...headers,
  });
  res.end(body);
}

function json(res, status, value) {
  send(res, status, JSON.stringify(value), { "Content-Type": "application/json; charset=utf-8" });
}

async function readJsonBody(req, maxBytes = 4096) {
  const chunks = [];
  let bytes = 0;
  for await (const chunk of req) {
    bytes += chunk.length;
    if (bytes > maxBytes) {
      const error = new Error("Request body is too large.");
      error.statusCode = 413;
      throw error;
    }
    chunks.push(chunk);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    const error = new Error("Request body must contain valid JSON.");
    error.statusCode = 400;
    throw error;
  }
}

async function loadUniverse() {
  if (!universePromise) {
    universePromise = fs.readFile(path.join(DASHBOARD_DIR, "market_cap_universe.json"), "utf8")
      .then((raw) => {
        const parsed = JSON.parse(raw);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          throw new Error("AMFI universe map has an invalid shape");
        }
        return parsed;
      })
      .catch((error) => {
        universePromise = null;
        throw error;
      });
  }
  return universePromise;
}

async function getNseClient() {
  if (!nseClientPromise) {
    nseClientPromise = (async () => {
      const client = new Client(
        { name: "project-athena-live-dashboard", version: "1.0.0" },
        { capabilities: {} },
      );
      const transport = new StreamableHTTPClientTransport(new URL(NSE_MCP_URL));
      await client.connect(transport);
      return client;
    })().catch((error) => {
      nseClientPromise = null;
      throw error;
    });
  }
  return nseClientPromise;
}

async function getNseBhavcopyClient() {
  if (!nseBhavcopyClientPromise) {
    nseBhavcopyClientPromise = (async () => {
      const client = new Client(
        { name: "project-athena-bhavcopy-dashboard", version: "1.0.0" },
        { capabilities: {} },
      );
      const transport = new StreamableHTTPClientTransport(new URL(NSE_BHAVCOPY_MCP_URL));
      await client.connect(transport);
      return client;
    })().catch((error) => {
      nseBhavcopyClientPromise = null;
      throw error;
    });
  }
  return nseBhavcopyClientPromise;
}


function parseToolResult(result) {
  if (result?.isError) throw new Error("NSE MCP returned a tool error");

  if (result?.structuredContent && typeof result.structuredContent === "object") {
    if (result.structuredContent.error) throw new Error(String(result.structuredContent.error));
    return result.structuredContent;
  }

  const textBlocks = (result?.content || [])
    .filter((item) => item?.type === "text")
    .map((item) => item.text);
  if (!textBlocks.length) throw new Error("NSE MCP response contained no text payload");

  let data;
  try {
    data = JSON.parse(textBlocks.join("\n"));
  } catch {
    throw new Error("NSE MCP returned an unexpected response format");
  }
  if (data?.error) throw new Error(String(data.error));
  return data;
}

async function getNseProviderHealth() {
  const now = Date.now();
  if (nseProviderHealthCache && now - nseProviderHealthCacheAt < NSE_PROVIDER_HEALTH_CACHE_TTL_MS) {
    return { ...nseProviderHealthCache, cached: true };
  }
  if (nseProviderHealthInFlight) return nseProviderHealthInFlight;

  nseProviderHealthInFlight = (async () => {
    const checkCmMarket = async () => {
      try {
        const client = await getNseClient();
        const listing = await client.listTools();
        const names = new Set((listing?.tools || []).map((tool) => tool.name));
        const required = ["cm_get_data_status", "cm_get_allstocks_status", "nse_get_market_movers", "cm_get_live_indices"];
        const toolAvailability = Object.fromEntries(required.map((name) => [name, names.has(name)]));
        const caches = {};
        for (const [key, name] of [
          ["marketMovers", "cm_get_data_status"],
          ["allStocks", "cm_get_allstocks_status"],
        ]) {
          if (!names.has(name)) {
            caches[key] = { status: "tool_missing" };
            continue;
          }
          try {
            caches[key] = parseToolResult(await client.callTool({ name, arguments: {} }));
          } catch (error) {
            caches[key] = {
              status: "probe_failed",
              error: error instanceof Error ? error.message : String(error),
            };
          }
        }
        return {
          transport: "connected",
          endpoint: NSE_MCP_URL,
          toolCount: names.size,
          requiredTools: toolAvailability,
          caches,
        };
      } catch (error) {
        nseClientPromise = null;
        return {
          transport: "unavailable",
          endpoint: NSE_MCP_URL,
          error: error instanceof Error ? error.message : String(error),
        };
      }
    };

    const checkBhavcopy = async () => {
      try {
        const client = await getNseBhavcopyClient();
        const listing = await client.listTools();
        const names = new Set((listing?.tools || []).map((tool) => tool.name));
        return {
          transport: "connected",
          endpoint: NSE_BHAVCOPY_MCP_URL,
          toolCount: names.size,
          requiredTools: {
            getStockHistory: names.has("get_stock_history"),
            getCorporateActions: names.has("get_corporate_actions"),
          },
        };
      } catch (error) {
        nseBhavcopyClientPromise = null;
        return {
          transport: "unavailable",
          endpoint: NSE_BHAVCOPY_MCP_URL,
          error: error instanceof Error ? error.message : String(error),
        };
      }
    };

    const [cmMarket, bhavcopy] = await Promise.all([checkCmMarket(), checkBhavcopy()]);
    return {
      checkedAt: new Date().toISOString(),
      overallStatus: cmMarket.transport === "connected" && bhavcopy.transport === "connected"
        ? "connected"
        : "degraded",
      providers: { cmMarket, bhavcopy },
      note: "Read-only transport and cache-health diagnostic. No stock quotes are exposed by this endpoint.",
    };
  })().then((health) => {
    nseProviderHealthCache = health;
    nseProviderHealthCacheAt = Date.now();
    return { ...health, cached: false };
  }).finally(() => {
    nseProviderHealthInFlight = null;
  });
  return nseProviderHealthInFlight;
}

async function fetchLiveSnapshot() {
  const universe = await loadUniverse();
  if (!Object.keys(universe).length) {
    throw new Error("Official AMFI market-cap map is empty; refusing to show unclassified quotes");
  }

  const client = await getNseClient();
  let result;
  try {
    result = await client.callTool({
      name: "nse_get_market_movers",
      arguments: { indexName: "", limit: 50 },
    });
  } catch (error) {
    nseClientPromise = null;
    throw error;
  }
  const response = parseToolResult(result);
  const data = response.data && typeof response.data === "object" ? response.data : response;
  const gainers = Array.isArray(data.gainers) ? data.gainers : [];
  const losers = Array.isArray(data.losers) ? data.losers : [];

  if (!gainers.length && !losers.length) {
    throw new Error("NSE did not return mover rows");
  }

  const asOf = data.gainersUpdatedAt || data.losersUpdatedAt || data.updatedAt || null;
  const mapped = [
    ...gainers.map((row) => mapMover(row, universe, "gainer", asOf)),
    ...losers.map((row) => mapMover(row, universe, "loser", asOf)),
  ].filter(Boolean);

  const unique = new Map();
  for (const quote of mapped) unique.set(quote.symbol, quote);
  const quotes = [...unique.values()]
    .sort((a, b) => b.changePct - a.changePct)
    .slice(0, MAX_QUOTE_ROWS);

  return {
    status: "connected",
    connected: true,
    source: "NSE CM Market MCP",
    feedMode: "delayed",
    delayNote: "NSE describes this feed as approximately 1–3 minutes behind real time. The request returns up to 50 gainers and 50 losers before Athena applies its AMFI Small-/Mid-cap filter; the upstream cache may refresh less frequently.",
    asOf: asOf || new Date().toISOString(),
    receivedAt: new Date().toISOString(),
    upstreamTimestampAvailable: Boolean(asOf),
    universe: "AMFI Small Cap + Mid Cap; SME platform excluded",
    cacheTtlSeconds: CM_MARKET_CACHE_TTL_MS / 1000,
    quotes,
  };
}

async function getSnapshot() {
  const now = Date.now();
  if (snapshotCache && now - snapshotCacheAt < CACHE_TTL_MS) {
    return { ...snapshotCache, cached: true };
  }
  if (inFlight) return inFlight;

  inFlight = fetchLiveSnapshot()
    .then((data) => {
      snapshotCache = data;
      snapshotCacheAt = Date.now();
      return { ...data, cached: false };
    })
    .finally(() => {
      inFlight = null;
    });
  return inFlight;
}


async function getUpstoxLiveSnapshot() {
  const token = process.env.UPSTOX_ANALYTICS_TOKEN;
  if (!token) {
    return {
      status: "not_configured",
      connected: false,
      source: "Upstox Full Market Quote API v2",
      feedMode: "live_snapshot",
      capturedAt: new Date().toISOString(),
      asOf: null,
      candidateCount: 0,
      quotesReceived: 0,
      quotes: [],
      error: "UPSTOX_ANALYTICS_TOKEN is not configured in the hosting environment. No NSE or stale-price fallback is used.",
    };
  }

  const now = Date.now();
  if (upstoxLiveCache && now - upstoxLiveCacheAt < UPSTOX_LIVE_CACHE_TTL_MS) {
    const cacheAgeSeconds = Math.max(0, (now - upstoxLiveCacheAt) / 1000);
    const quotes = upstoxLiveCache.quotes.map((quote) => {
      const quoteAgeSeconds = quote.quoteAgeSeconds === null
        ? null
        : quote.quoteAgeSeconds + cacheAgeSeconds;
      const lastTradeAgeSeconds = quote.lastTradeAgeSeconds === null
        ? null
        : quote.lastTradeAgeSeconds + cacheAgeSeconds;
      // Cache aging may invalidate a fresh quote, but must never rehabilitate
      // a timestamp that failed validation when the provider response arrived.
      const quoteFresh = quote.quoteFresh === true &&
        quoteAgeSeconds !== null && quoteAgeSeconds <= 120;
      const lastTradeFresh = quote.lastTradeFresh === true &&
        lastTradeAgeSeconds !== null && lastTradeAgeSeconds <= 120;
      const marketDataUsable = quote.last !== null && quote.last > 0 &&
        quoteFresh && lastTradeFresh && quote.twoSidedBook;
      return {
        ...quote,
        quoteAgeSeconds,
        lastTradeAgeSeconds,
        quoteFresh,
        lastTradeFresh,
        marketDataUsable,
        marketDataStatus: marketDataUsable
          ? "fresh_quote_recent_trade_two_sided_book"
          : !quoteFresh
            ? "quote_snapshot_stale_or_timestamp_missing"
            : !lastTradeFresh
              ? "last_trade_stale_or_timestamp_missing"
              : "two_sided_book_unavailable",
      };
    });
    return {
      ...upstoxLiveCache,
      quotes,
      cached: true,
      cacheAgeSeconds,
      cacheTtlSeconds: UPSTOX_LIVE_CACHE_TTL_MS / 1000,
    };
  }
  if (upstoxLiveInFlight) return upstoxLiveInFlight;

  upstoxLiveInFlight = (async () => {
    const [raw, symbolMapRaw, isinMapRaw] = await Promise.all([
      fs.readFile(path.join(DASHBOARD_DIR, "dashboard_data.json"), "utf8"),
      fs.readFile(path.join(DASHBOARD_DIR, "market_cap_universe.json"), "utf8"),
      fs.readFile(path.join(DASHBOARD_DIR, "market_cap_isin_universe.json"), "utf8"),
    ]);
    const radarPayload = JSON.parse(raw);
    const candidates = selectUpstoxEligibleUniverse(
      radarPayload.radar,
      JSON.parse(symbolMapRaw),
      JSON.parse(isinMapRaw),
    );
    const snapshot = await fetchUpstoxLiveSnapshot({
      token,
      candidates,
      now: new Date(),
    });
    snapshot.radarSessionDate = radarPayload.summary?.latest || null;
    snapshot.radarBuiltAt = radarPayload.summary?.buildUtc || null;
    snapshot.cacheTtlSeconds = UPSTOX_LIVE_CACHE_TTL_MS / 1000;

    if (snapshot.status === "connected" || snapshot.status === "partial") {
      upstoxLiveCache = snapshot;
      upstoxLiveCacheAt = Date.now();
    }
    return { ...snapshot, cached: false, cacheAgeSeconds: 0 };
  })().finally(() => {
    upstoxLiveInFlight = null;
  });

  return upstoxLiveInFlight;
}


async function getTradeFilterLiveSnapshot() {
  // NSE-only research mode: delayed CM Market snapshots are display-only and
  // do not provide execution-grade order-book depth or verified private-use rights.
  // Keep paper-trade admission fail-closed; do not call Upstox or use old quotes.
  return {
    status: "not_certified",
    mode: "fail_closed",
    source: "NSE-only research mode",
    asOf: new Date().toISOString(),
    candidateCount: 0,
    conditionalPaperEligible: 0,
    researchOnly: 0,
    untradeable: 0,
    candidates: [],
    feed: {
      status: "not_queried",
      source: "NSE CM Market MCP",
      asOf: null,
      quotesReceived: 0,
      error: null,
    },
    dataLimitations: [
      "NSE CM Market MCP quotes are delayed informational snapshots, not execution-grade order-book depth.",
      "No Upstox feed is used in NSE-only mode.",
      "Paper-trade admission remains disabled until a rights-verified, execution-grade NSE data source and all trade-filter inputs are available.",
    ],
  };
}

async function getCmMarketSnapshot() {
  const now = Date.now();
  if (cmMarketCache && now - cmMarketCacheAt < CM_MARKET_CACHE_TTL_MS) {
    return { ...cmMarketCache, cached: true };
  }
  if (cmMarketInFlight) return cmMarketInFlight;
  cmMarketInFlight = (async () => {
    try {
      const client = await getNseClient();
      const snapshot = await fetchCmMarketSnapshot(client);
      cmMarketCache = snapshot;
      cmMarketCacheAt = Date.now();
      return { ...snapshot, cached: false, cacheTtlSeconds: CM_MARKET_CACHE_TTL_MS / 1000 };
    } catch (error) {
      nseClientPromise = null;
      throw error;
    }
  })().finally(() => {
    cmMarketInFlight = null;
  });
  return cmMarketInFlight;
}


async function getFreeResearchSnapshot(candidates, forecast) {
  const now = Date.now();
  const cacheKey = [
    forecast.batchId || "",
    forecast.targetSession || "",
    forecast.publishedAt || "",
    ...candidates.map((row) => row.symbol + "|" + row.isin + "|" + String(row.consensusScore ?? "")),
  ].join(",");
  if (freeResearchCache && freeResearchCacheKey === cacheKey &&
      now - freeResearchCacheAt < FREE_RESEARCH_CACHE_TTL_MS) {
    return {
      ...freeResearchCache,
      cached: true,
      cacheAgeSeconds: Math.max(0, Math.floor((now - freeResearchCacheAt) / 1000)),
      cacheTtlSeconds: Math.floor(FREE_RESEARCH_CACHE_TTL_MS / 1000),
    };
  }
  const pending = freeResearchInFlight.get(cacheKey);
  if (pending) return pending;

  const request = (async () => {
    const client = await getNseClient();
    const market = await fetchCmWatchlistQuotes(client, candidates);
    const snapshot = buildFreeResearchSnapshot({
      candidates,
      stocks: Array.isArray(market.stocks) ? market.stocks : [],
      forecast,
      receivedAt: market.receivedAt || new Date().toISOString(),
      feedFreshness: market.feedFreshness || null,
    });
    snapshot.source = market.source || snapshot.source;
    snapshot.sourceStatus = market.status;
    snapshot.providerStatus = market.providerStatus || market.status;
    snapshot.dataMode = market.dataMode || snapshot.dataMode;
    snapshot.expectedDelay = market.expectedDelay || snapshot.expectedDelay;
    snapshot.error = market.unavailableReason || null;
    snapshot.feedFreshness = market.feedFreshness || snapshot.feedFreshness;
    snapshot.missingSymbols = market.missingSymbols || undefined;
    snapshot.quoteFailures = market.quoteFailures || undefined;
    snapshot.limitations = [...snapshot.limitations, ...(market.limitations || [])];
    freeResearchCache = snapshot;
    freeResearchCacheKey = cacheKey;
    freeResearchCacheAt = Date.now();
    return { ...snapshot, cached: false, cacheAgeSeconds: 0, cacheTtlSeconds: Math.floor(FREE_RESEARCH_CACHE_TTL_MS / 1000) };
  })();

  freeResearchInFlight.set(cacheKey, request);
  try {
    return await request;
  } finally {
    if (freeResearchInFlight.get(cacheKey) === request) freeResearchInFlight.delete(cacheKey);
  }
}

function indiaCalendarDate(date = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return values.year + "-" + values.month + "-" + values.day;
}

async function findVerifiedRadarCandidate(symbol) {
  const [raw, symbolMapRaw, isinMapRaw] = await Promise.all([
    fs.readFile(path.join(DASHBOARD_DIR, "dashboard_data.json"), "utf8"),
    fs.readFile(path.join(DASHBOARD_DIR, "market_cap_universe.json"), "utf8"),
    fs.readFile(path.join(DASHBOARD_DIR, "market_cap_isin_universe.json"), "utf8"),
  ]);
  const payload = JSON.parse(raw);
  const symbolMap = JSON.parse(symbolMapRaw);
  const isinMap = JSON.parse(isinMapRaw);
  const rows = Array.isArray(payload.radar) ? payload.radar : [];
  const matches = rows.filter((row) =>
    String(row?.symbol || "").toUpperCase() === symbol &&
    String(row?.series || "").toUpperCase() === "EQ" &&
    row?.assetClass === "Equity" &&
    ["Small Cap", "Mid Cap"].includes(row?.marketCapClass) &&
    /^INE[A-Z0-9]{9}$/.test(String(row?.isin || "")) &&
    symbolMap[symbol] === row.marketCapClass &&
    isinMap[row.isin] === row.marketCapClass
  );
  const uniqueIsins = new Set(matches.map((row) => row.isin));
  if (matches.length !== 1 || uniqueIsins.size !== 1) {
    throw new Error("No unique, current Radar symbol/series/ISIN/AMFI mapping is available for this instrument");
  }
  return matches[0];
}

async function getNseDailyHistory(symbol, { forceRefresh = false } = {}) {
  const now = Date.now();
  const cached = nseDailyHistoryCache.get(symbol);
  if (!forceRefresh && cached && now - cached.at < NSE_DAILY_HISTORY_CACHE_TTL_MS) {
    return { ...cached.value, cached: true };
  }
  const pending = nseDailyHistoryInFlight.get(symbol);
  if (pending) return pending;
  const request = (async () => {
    try {
      const candidate = await findVerifiedRadarCandidate(symbol);
      const client = await getNseBhavcopyClient();
      const value = await fetchNseDailyHistory(candidate.symbol, { client });
      nseDailyHistoryCache.set(symbol, { at: Date.now(), value });
      return { ...value, cached: false };
    } catch (error) {
      nseBhavcopyClientPromise = null;
      throw error;
    }
  })();
  nseDailyHistoryInFlight.set(symbol, request);
  try {
    return await request;
  } finally {
    if (nseDailyHistoryInFlight.get(symbol) === request) nseDailyHistoryInFlight.delete(symbol);
  }
}

async function getUpstoxChartCandles(symbol, series, timeframe, { forceRefresh = false } = {}) {
  const token = process.env.UPSTOX_ANALYTICS_TOKEN;
  if (!token) throw new Error("UPSTOX_ANALYTICS_TOKEN is not configured on Render.");
  const selectedTimeframe = String(timeframe || "1D").trim();
  const interval = selectedTimeframe === "1D" ? null : Number(selectedTimeframe.replace(/m$/i, ""));
  if (selectedTimeframe !== "1D" && ![1, 2, 3, 5, 10, 15, 30].includes(interval)) {
    throw new TypeError("Unsupported chart timeframe. Choose 1D, 1m, 2m, 3m, 5m, 10m, 15m or 30m.");
  }
  const ticker = String(symbol || "").trim().toUpperCase();
  const selectedSeries = String(series || "EQ").trim().toUpperCase();
  const cacheKey = ticker + "|" + selectedSeries + "|" + selectedTimeframe;
  const now = Date.now();
  const cached = upstoxCandleCache.get(cacheKey);
  const cacheTtl = selectedTimeframe === "1D" ? UPSTOX_DAILY_CANDLE_CACHE_TTL_MS : UPSTOX_CANDLE_CACHE_TTL_MS;
  if (!forceRefresh && cached && now - cached.at < cacheTtl) {
    return { ...cached.value, cached: true, cacheAgeSeconds: Math.floor((now - cached.at) / 1000) };
  }
  const pending = upstoxCandleInFlight.get(cacheKey);
  if (pending) return pending;

  const request = (async () => {
    const instrument = await resolveUpstoxNseEquity(ticker, { series: selectedSeries });
    const value = selectedTimeframe === "1D"
      ? await fetchUpstoxDailyCandles({ token, instrumentKey: instrument.instrumentKey })
      : await fetchUpstoxIntradayCandles({ token, instrumentKey: instrument.instrumentKey, interval });
    const payload = {
      ...value,
      symbol: instrument.symbol,
      series: instrument.series,
      instrumentKey: instrument.instrumentKey,
      instrumentName: instrument.name,
      marketDataStatus: "provider_response_received",
    };
    upstoxCandleCache.set(cacheKey, { at: Date.now(), value: payload });
    return { ...payload, cached: false, cacheAgeSeconds: 0 };
  })();
  upstoxCandleInFlight.set(cacheKey, request);
  try {
    return await request;
  } finally {
    if (upstoxCandleInFlight.get(cacheKey) === request) upstoxCandleInFlight.delete(cacheKey);
  }
}

async function serveStatic(res, pathname) {
  const relative = pathname === "/" ? "index.html" : decodeURIComponent(pathname.replace(/^\/+/, ""));
  if (relative.includes("\\") || relative.split("/").some((part) => part === "..")) {
    send(res, 400, "Bad path");
    return;
  }

  const filePath = path.resolve(DASHBOARD_DIR, relative);
  if (!filePath.startsWith(DASHBOARD_DIR + path.sep)) {
    send(res, 403, "Forbidden");
    return;
  }

  try {
    let body = await fs.readFile(filePath);
    if (relative === "index.html") {
      let html = body.toString("utf8");
      // Bootstrap Neon Watchlist before the existing UI reads its legacy localStorage cache.
      if (html.includes('<script src="watchlist.js" defer></script>')) {
        html = html.replace('<script src="watchlist.js" defer></script>', '<script src="watchlist_sync.js" defer></script>');
      }
      if (!html.includes('src="cm_market.js"')) {
        html = html.replace("</body>", '<script src="cm_market.js" defer></script></body>');
      }
      if (!html.includes('src="live_platform.js"')) {
        html = html.replace("</body>", '<script src="live_platform.js" defer></script></body>');
      }
      body = Buffer.from(html);
    }
    const ext = path.extname(filePath).toLowerCase();
    const contentType = ext === ".html" ? "text/html; charset=utf-8" :
      ext === ".js" ? "text/javascript; charset=utf-8" :
      ext === ".json" ? "application/json; charset=utf-8" :
      ext === ".css" ? "text/css; charset=utf-8" : "application/octet-stream";
    send(res, 200, body, { "Content-Type": contentType });
  } catch {
    send(res, 404, "Not found");
  }
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || "/", "http://localhost");
  if (url.pathname.startsWith("/api/upstox/")) {
    json(res, 410, {
      status: "disabled",
      source: "NSE-only mode",
      error: "Upstox endpoints are disabled. Use NSE Bhavcopy and NSE CM Market endpoints.",
    });
    return;
  }

  if (url.pathname === "/health") {
    json(res, 200, { ok: true, service: "project-athena-dashboard" });
    return;
  }

  // Public, read-only provider diagnostic. It exposes connectivity and cache
  // health only; it never returns stock data, credentials or dashboard content.
  if (url.pathname === "/health/market-data") {
    try {
      json(res, 200, await getNseProviderHealth());
    } catch (error) {
      json(res, 200, {
        checkedAt: new Date().toISOString(),
        overallStatus: "degraded",
        error: error instanceof Error ? error.message : "Market-data health probe failed",
      });
    }
    return;
  }


  // Scheduled job endpoint. It requires a separate secret stored in Render and GitHub Actions.
  if (req.method === "POST" && url.pathname === "/api/internal/watchlist/eod-review") {
    const expectedSecret = process.env.ATHENA_JOB_SECRET;
    const suppliedSecret = String(req.headers["x-athena-job-secret"] || "");
    if (!expectedSecret || !safeEqual(suppliedSecret, expectedSecret)) {
      json(res, 401, { status: "unauthorized", error: "A valid Athena job secret is required." });
      return;
    }

    let runId = null;
    try {
      runId = await startWatchlistJobRun("watchlist-eod-review");
      if (!isAfterNseClose()) {
        await finishWatchlistJobRun(runId, { status: "skipped_before_close", details: { reason: "NSE cash session has not closed." } });
        json(res, 409, { status: "skipped_before_close", message: "The NSE cash session has not closed yet." });
        return;
      }

      const items = await listWatchlistItems();
      if (!items.length) {
        await finishWatchlistJobRun(runId, { status: "no_watchlist_items", details: { reason: "The persistent Watchlist is empty." } });
        json(res, 200, { status: "no_watchlist_items", processed: 0 });
        return;
      }

      const previousReview = await getLatestWatchlistEodReview();
      const password = process.env.ATHENA_DASHBOARD_PASSWORD;
      if (!password) throw new Error("ATHENA_DASHBOARD_PASSWORD is not configured.");
      const basicAuth = "Basic " + Buffer.from("athena:" + password, "utf8").toString("base64");
      const performanceResponse = await fetch("http://127.0.0.1:" + PORT + "/api/nse/watchlist-performance", {
        method: "POST",
        headers: { Authorization: basicAuth, "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ items, refreshDaily: true, includeNews: true }),
        signal: AbortSignal.timeout(8 * 60 * 1000),
      });
      const report = await performanceResponse.json().catch(() => ({}));
      if (!performanceResponse.ok && !Array.isArray(report.rows)) {
        throw new Error(report.error || "The NSE Watchlist performance analysis failed.");
      }
      if (report.afterClose !== true || !/^\d{4}-\d{2}-\d{2}$/.test(String(report.sessionDate || ""))) {
        throw new Error("The provider did not return a verified completed NSE session date.");
      }

      const availableRows = (report.rows || []).filter((row) => row && row.status === "available");
      if (!availableRows.length) {
        throw new Error("No Watchlist stocks returned usable completed-session analysis. The review was not saved.");
      }

      if (previousReview && String(report.sessionDate) <= String(previousReview.sessionDate)) {
        await finishWatchlistJobRun(runId, {
          status: "already_processed",
          sessionDate: report.sessionDate,
          details: { existingReviewDate: previousReview.sessionDate, stockCount: availableRows.length },
        });
        json(res, 200, {
          status: "already_processed",
          sessionDate: report.sessionDate,
          message: "This NSE session already has a saved review; no duplicate was created.",
        });
        return;
      }

      const saved = await saveWatchlistEodReview(report.sessionDate, report);
      await finishWatchlistJobRun(runId, {
        status: saved.created ? "complete" : "already_processed",
        sessionDate: report.sessionDate,
        details: { stockCount: availableRows.length, requestedCount: items.length },
      });
      json(res, 200, {
        status: saved.created ? "complete" : "already_processed",
        sessionDate: report.sessionDate,
        stockCount: availableRows.length,
        generatedAt: saved.generatedAt,
      });
    } catch (error) {
      if (runId !== null) {
        try {
          await finishWatchlistJobRun(runId, {
            status: "failed",
            details: { error: error instanceof Error ? error.message : String(error) },
          });
        } catch (_) {}
      }
      json(res, 503, {
        status: "eod_review_failed",
        error: error instanceof Error ? error.message : "Scheduled Watchlist EOD review failed.",
      });
    }
    return;
  }

  const auth = authorized(req);
  if (auth.setupRequired) {
    send(res, 503, "Set ATHENA_DASHBOARD_PASSWORD in the hosting service environment before using Athena.");
    return;
  }
  if (!auth.ok) {
    send(res, 401, "Authentication required", {
      "WWW-Authenticate": 'Basic realm="Project Athena", charset="UTF-8"',
    });
    return;
  }




  if (req.method === "GET" && url.pathname === "/api/watchlist") {
    try {
      const items = await listWatchlistItems();
      json(res, 200, { status: "connected", items });
    } catch (error) {
      json(res, 503, { status: "database_unavailable", error: error instanceof Error ? error.message : "Watchlist database unavailable." });
    }
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/watchlist/import") {
    try {
      const body = await readJsonBody(req, 65_536);
      const items = await mergeWatchlistItems(body.items);
      json(res, 200, { status: "connected", imported: true, items });
    } catch (error) {
      json(res, error?.statusCode || (error instanceof TypeError ? 400 : 503), {
        status: "database_unavailable",
        error: error instanceof Error ? error.message : "Watchlist import failed.",
      });
    }
    return;
  }

  if (req.method === "PUT" && url.pathname === "/api/watchlist") {
    try {
      const body = await readJsonBody(req, 65_536);
      if (!Array.isArray(body.items) || body.items.length > 100) {
        json(res, 400, { status: "invalid_request", error: "Provide at most 100 Watchlist stocks." });
        return;
      }
      const items = await replaceWatchlistItems(body.items);
      json(res, 200, { status: "connected", items });
    } catch (error) {
      json(res, error?.statusCode || (error instanceof TypeError ? 400 : 503), {
        status: "database_unavailable",
        error: error instanceof Error ? error.message : "Watchlist save failed.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/watchlist/eod-review/latest") {
    try {
      const review = await getLatestWatchlistEodReview();
      json(res, 200, { status: "connected", review });
    } catch (error) {
      json(res, 503, { status: "database_unavailable", error: error instanceof Error ? error.message : "Saved EOD review unavailable." });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/watchlist/status") {
    try {
      json(res, 200, { status: "connected", database: await getWatchlistDatabaseStatus() });
    } catch (error) {
      json(res, 503, { status: "database_unavailable", error: error instanceof Error ? error.message : "Watchlist database unavailable." });
    }
    return;
  }

  if (req.method === "DELETE" && url.pathname === "/api/watchlist") {
    try {
      const symbol = String(url.searchParams.get("symbol") || "").trim().toUpperCase();
      const series = String(url.searchParams.get("series") || "EQ").trim().toUpperCase();
      const items = await removeWatchlistItem(symbol, series);
      json(res, 200, { status: "connected", items });
    } catch (error) {
      json(res, error instanceof TypeError ? 400 : 503, {
        status: "database_unavailable",
        error: error instanceof Error ? error.message : "Watchlist delete failed.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/live/free-research") {
    const requestedLimit = Number.parseInt(url.searchParams.get("limit") || "10", 10);
    const limit = Number.isFinite(requestedLimit) ? Math.max(1, Math.min(15, requestedLimit)) : 10;
    try {
      // The NSE Monitor follows Athena's native, risk-adjusted daily focus list.
      // The pointer is accepted only when it matches the same-day shadow snapshot.
      // The assistant forecast supplies the next NSE target session and model status,
      // never the candidate names. No historical Radar or stale assistant fallback.
      const [focusRaw, shadowRaw, symbolMapRaw, isinMapRaw, calendarRaw] = await Promise.all([
        fs.readFile(path.join(ROOT, "data", "focus", "current.json"), "utf8"),
        fs.readFile(path.join(ROOT, "data", "shadow", "current.json"), "utf8"),
        fs.readFile(path.join(DASHBOARD_DIR, "market_cap_universe.json"), "utf8"),
        fs.readFile(path.join(DASHBOARD_DIR, "market_cap_isin_universe.json"), "utf8"),
        fs.readFile(path.join(ROOT, "data", "calendar", "nse_cash_equity_calendar.json"), "utf8"),
      ]);
      const focus = JSON.parse(focusRaw);
      const shadow = JSON.parse(shadowRaw);
      const calendar = JSON.parse(calendarRaw);
      const forecast = buildNativeFocusForecast({
        focus,
        shadow,
        calendar,
        today: indiaCalendarDate(),
      });
      if (forecast.status !== "available") {
        const blocked = buildFreeResearchSnapshot({
          candidates: [],
          stocks: [],
          forecast: {
            ...forecast,
            forecastDate: indiaCalendarDate(),
            targetSession: assistantForecast?.targetSession || null,
            noResearchDiscoveries: null,
            discoveryStatus: "data_blocked",
          },
          receivedAt: new Date().toISOString(),
        });
        blocked.status = forecast.status === "stale_forecast" ? "stale_forecast" : "data_unavailable";
        blocked.providerStatus = "not_queried_invalid_or_stale_native_focus";
        blocked.error = null;
        blocked.unavailableReason = forecast.reason;
        blocked.limitations = [...blocked.limitations, forecast.reason];
        json(res, forecast.status === "stale_forecast" ? 200 : 503, blocked);
        return;
      }

      const candidates = selectForecastResearchCandidates(
        forecast.researchCandidates,
        JSON.parse(symbolMapRaw),
        JSON.parse(isinMapRaw),
        limit,
      );
      if (!candidates.length) {
        const noDiscoveries = forecast.noResearchDiscoveries === true;
        const empty = buildFreeResearchSnapshot({
          candidates: [],
          stocks: [],
          forecast,
          receivedAt: new Date().toISOString(),
        });
        empty.providerStatus = noDiscoveries
          ? "not_queried_no_research_discoveries"
          : "not_queried_no_valid_native_focus_candidates";
        empty.sourceStatus = "not_queried";
        empty.identityValidationStatus = noDiscoveries ? "not_applicable_no_discoveries" : "no_candidates_passed";
        empty.error = noDiscoveries
          ? null
          : "The native focus list contains candidates, but none passed current AMFI symbol/ISIN identity checks. No historical Radar fallback was used.";
        json(res, noDiscoveries ? 200 : 503, empty);
        return;
      }

      const snapshot = await getFreeResearchSnapshot(candidates, forecast);
      json(res, snapshot.status === "connected" ? 200 : 503, snapshot);
    } catch (error) {
      nseClientPromise = null;
      json(res, 503, {
        engine: "athena_native_focus_market_monitor_v3",
        status: "data_unavailable",
        source: "NSE CM Market MCP",
        candidateSource: "Athena native daily focus list · risk-adjusted research priority",
        candidateListType: "native_daily_research_focus",
        dataMode: "delayed_informational_snapshot",
        capturedAt: new Date().toISOString(),
        forecastDate: null,
        targetSession: null,
        discoveryAsOf: null,
        forecastBatchId: null,
        candidateCount: 0,
        quotesReceived: 0,
        rows: [],
        signalPolicy: "The NSE Monitor uses only the current validated native focus list; it does not fall back to historical Radar or a stale assistant list.",
        error: error instanceof Error ? error.message : "Current native focus market snapshot unavailable",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/upstox/instruments") {
    try {
      const query = String(url.searchParams.get("query") || "");
      const series = url.searchParams.get("series");
      const results = await searchUpstoxNseEquities(query, { series, limit: 15 });
      json(res, 200, {
        status: "connected",
        source: "Upstox NSE BOD instrument master",
        capturedAt: new Date().toISOString(),
        count: results.length,
        instruments: results,
      });
    } catch (error) {
      json(res, error instanceof TypeError ? 400 : 503, {
        status: "instrument_search_unavailable",
        source: "Upstox NSE BOD instrument master",
        error: error instanceof Error ? error.message : "Upstox instrument search failed.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/upstox/candles") {
    const symbol = String(url.searchParams.get("symbol") || "").trim().toUpperCase();
    const series = String(url.searchParams.get("series") || "EQ").trim().toUpperCase();
    const timeframe = String(url.searchParams.get("timeframe") || "1D").trim();
    try {
      const result = await getUpstoxChartCandles(symbol, series, timeframe, {
        forceRefresh: url.searchParams.get("refresh") === "1",
      });
      json(res, 200, result);
    } catch (error) {
      const badRequest = error instanceof TypeError;
      json(res, badRequest ? 400 : 503, {
        status: "candles_unavailable",
        source: timeframe === "1D" ? "Upstox Historical Candle Data V3" : "Upstox Intraday Candle Data V3",
        symbol, series, timeframe, candles: [],
        error: error instanceof Error ? error.message : "Upstox candle request failed.",
      });
    }
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/upstox/watchlist-performance") {
    try {
      const body = await readJsonBody(req, 65_536);
      if (!Array.isArray(body?.items) || body.items.length < 1 || body.items.length > 100) {
        json(res, 400, { status: "invalid_request", error: "Provide between 1 and 100 saved NSE stock entries." });
        return;
      }
      const token = process.env.UPSTOX_ANALYTICS_TOKEN;
      if (!token) throw new Error("UPSTOX_ANALYTICS_TOKEN is not configured on Render.");
      const seen = new Set();
      const requested = body.items.map((item) => ({
        symbol: String(item?.symbol || "").trim().toUpperCase(),
        series: String(item?.series || "EQ").trim().toUpperCase(),
        name: String(item?.name || item?.symbol || "").trim().slice(0, 120),
      })).filter((item) => {
        if (!/^[A-Z0-9&.-]{1,30}$/.test(item.symbol) ||
            !["EQ", "BE", "BZ", "SM", "ST", "SZ"].includes(item.series)) return false;
        const key = item.symbol + "|" + item.series;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
      if (!requested.length) {
        json(res, 400, { status: "invalid_request", error: "No valid NSE equity symbols were supplied." });
        return;
      }

      const resolution = await Promise.all(requested.map(async (item) => {
        try {
          const instrument = await resolveUpstoxNseEquity(item.symbol, { series: item.series });
          return { ...instrument, name: item.name || instrument.name, resolutionStatus: "verified" };
        } catch (error) {
          return { ...item, resolutionStatus: "unavailable", error: error instanceof Error ? error.message : "Instrument resolution failed." };
        }
      }));
      const instruments = resolution.filter((item) => item.resolutionStatus === "verified");
      if (!instruments.length) {
        json(res, 503, {
          status: "data_unavailable",
          source: "Upstox NSE instrument master",
          capturedAt: new Date().toISOString(),
          rows: [],
          failures: resolution.map((item) => ({ symbol: item.symbol, series: item.series, error: item.error })),
        });
        return;
      }

      const [quoteSnapshot, dailyResults] = await Promise.all([
        fetchUpstoxWatchlistSnapshot({ token, instruments }),
        (async () => {
          const output = [];
          let cursor = 0;
          const workers = Array.from({ length: Math.min(4, instruments.length) }, async () => {
            while (cursor < instruments.length) {
              const index = cursor++;
              const instrument = instruments[index];
              try {
                const history = await getUpstoxChartCandles(instrument.symbol, instrument.series, "1D", {
                  forceRefresh: body.refreshDaily === true,
                });
                output[index] = { instrument, history, error: null };
              } catch (error) {
                output[index] = { instrument, history: null, error: error instanceof Error ? error.message : "Daily candle request failed." };
              }
            }
          });
          await Promise.all(workers);
          return output;
        })(),
      ]);

      const quoteByKey = new Map((quoteSnapshot.quotes || []).map((quote) => [quote.instrumentKey, quote]));
      const rows = dailyResults.map((entry) => {
        if (!entry || entry.error || !entry.history) {
          return {
            symbol: entry?.instrument?.symbol || "UNKNOWN",
            series: entry?.instrument?.series || "EQ",
            status: "daily_history_unavailable",
            error: entry?.error || "Daily NSE Bhavcopy history is unavailable.",
          };
        }
        try {
          const performance = buildWatchlistPerformance({
            instrument: entry.instrument,
            quote: quoteByKey.get(entry.instrument.instrumentKey) || null,
            candles: entry.history.candles,
          });
          return { ...performance, name: entry.instrument.name || entry.instrument.symbol };
        } catch (error) {
          return {
            symbol: entry.instrument.symbol,
            series: entry.instrument.series,
            status: "analysis_unavailable",
            error: error instanceof Error ? error.message : "Watchlist analysis failed.",
          };
        }
      });

      const afterClose = isAfterNseClose();
      const positiveMovers = rows
        .filter((row) => row.status === "available" && Number.isFinite(row.dailyChangePct) && row.dailyChangePct > 0)
        .sort((a, b) => b.dailyChangePct - a.dailyChangePct)
        .slice(0, 5);
      if (afterClose && body.includeNews === true && positiveMovers.length) {
        const bySymbol = new Map(instruments.map((item) => [item.symbol, item]));
        let newsIndex = 0;
        const newsWorkers = Array.from({ length: Math.min(3, positiveMovers.length) }, async () => {
          while (newsIndex < positiveMovers.length) {
            const row = positiveMovers[newsIndex++];
            const instrument = bySymbol.get(row.symbol);
            row.news = await fetchCompanyNewsForSession({
              symbol: row.symbol,
              companyName: row.name || instrument?.name || row.symbol,
              sessionDate: row.sessionDate,
            });
          }
        });
        await Promise.all(newsWorkers);
      }

      const successfulRows = rows.filter((row) => row.status === "available").length;
      json(res, successfulRows ? 200 : 503, {
        status: successfulRows === rows.length && resolution.length === requested.length ? "connected" : "partial",
        source: "NSE Bhavcopy daily OHLCV",
        capturedAt: new Date().toISOString(),
        afterClose,
        sessionDate: rows.filter((row) => row.status === "available").map((row) => row.sessionDate).sort().at(-1) || null,
        requestedCount: requested.length,
        resolvedCount: instruments.length,
        rows,
        failures: resolution.filter((item) => item.resolutionStatus !== "verified").map((item) => ({
          symbol: item.symbol, series: item.series, error: item.error,
        })),
        quoteStatus: quoteSnapshot.status,
        quoteSource: quoteSnapshot.source,
        quoteCapturedAt: quoteSnapshot.capturedAt,
        quoteCoveragePct: quoteSnapshot.quoteCoveragePct,
        quoteFailures: quoteSnapshot.failures,
        outperformerCount: rows.filter((row) => row.strongMover).length,
        positiveMoverCount: positiveMovers.length,
        newsStatus: afterClose && body.includeNews === true ? "requested_for_top_positive_movers" : "not_requested",
        limitations: [
          "Daily and intraday returns are derived from the latest completed Upstox daily candle or a fresh Upstox quote, with the source basis shown per row.",
          "During the cash session, daily technical levels use completed sessions only and exclude the current incomplete daily bar.",
          "Live session volume is partial until market close; do not compare it with a full-day average as though the session were complete.",
          "Technical drivers are explanatory observations, not causal attribution or calibrated forecasts.",
          "News search matches are leads to verify, not proof that an announcement caused a price move.",
          "NSE-only research mode; no Upstox feed or broker data is used.",
        ],
      });
    } catch (error) {
      json(res, 503, {
        status: "data_unavailable",
        source: "Upstox private Watchlist performance service",
        capturedAt: new Date().toISOString(),
        rows: [],
        error: error instanceof Error ? error.message : "Watchlist performance request failed.",
      });
    }
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/upstox/analysis/candlestick") {
    try {
      const body = await readJsonBody(req);
      const symbol = String(body?.symbol || "").trim().toUpperCase();
      const series = String(body?.series || "EQ").trim().toUpperCase();
      const history = await getUpstoxChartCandles(symbol, series, "1D");
      const analysisCandles = body?.asOf
        ? candlesThroughDate(history.candles, String(body.asOf))
        : history.candles;
      const report = analyzeCandlesticks(symbol, analysisCandles);
      report.source = history.source;
      report.dataMode = history.dataMode;
      report.sourceTimestamp = history.sourceTimestamp;
      report.instrumentKey = history.instrumentKey;
      report.warnings = (report.warnings || []).concat(history.limitations || []);
      json(res, 200, report);
    } catch (error) {
      const statusCode = error?.statusCode ||
        (error instanceof TypeError || error instanceof RangeError ? 422 : 503);
      json(res, statusCode, {
        status: "analysis_unavailable",
        error: error instanceof Error ? error.message : "Upstox candlestick analysis failed.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/nse/instruments") {
    const query = String(url.searchParams.get("query") || "").trim().toUpperCase();
    const limit = Math.max(1, Math.min(30, Number(url.searchParams.get("limit") || 20)));
    if (query.length < 1 || query.length > 40) {
      json(res, 400, { status: "invalid_request", error: "Provide a short NSE symbol or company-name search." });
      return;
    }
    try {
      const data = JSON.parse(await fs.readFile(path.join(DASHBOARD_DIR, "dashboard_data.json"), "utf8"));
      const instruments = (Array.isArray(data.radar) ? data.radar : [])
        .filter((row) => ["EQ", "BZ"].includes(String(row.series || "").toUpperCase()))
        .filter((row) => ["Small Cap", "Mid Cap"].includes(String(row.marketCapClass || "")))
        .filter((row) => String(row.symbol || "").toUpperCase().includes(query) ||
          String(row.name || row.companyName || "").toUpperCase().includes(query))
        .sort((a, b) => Number(b.score || 0) - Number(a.score || 0))
        .slice(0, limit)
        .map((row) => ({
          symbol: String(row.symbol || "").toUpperCase(),
          series: String(row.series || "EQ").toUpperCase(),
          name: row.name || row.companyName || row.symbol,
          isin: row.isin || null,
          marketCapClass: row.marketCapClass || null,
        }));
      json(res, 200, {
        status: "available",
        source: "NSE-verified Athena Small/Mid-cap Radar universe",
        count: instruments.length,
        instruments,
      });
    } catch (error) {
      json(res, 503, {
        status: "data_unavailable",
        source: "NSE-verified Athena Small/Mid-cap Radar universe",
        count: 0,
        instruments: [],
        error: error instanceof Error ? error.message : "NSE Radar instrument search unavailable.",
      });
    }
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/nse/watchlist-performance") {
    try {
      const body = await readJsonBody(req, 65_536);
      if (!Array.isArray(body?.items) || body.items.length < 1 || body.items.length > 100) {
        json(res, 400, { status: "invalid_request", error: "Provide between 1 and 100 saved NSE Radar stocks." });
        return;
      }
      const seen = new Set();
      const requested = body.items.map((item) => ({
        symbol: String(item?.symbol || "").trim().toUpperCase(),
        series: String(item?.series || "EQ").trim().toUpperCase(),
        name: String(item?.name || item?.symbol || "").trim().slice(0, 120),
      })).filter((item) => {
        if (!/^[A-Z0-9&.-]{1,30}$/.test(item.symbol) || !["EQ", "BZ"].includes(item.series)) return false;
        const key = item.symbol + "|" + item.series;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
      if (!requested.length) {
        json(res, 400, { status: "invalid_request", error: "No valid Small/Mid-cap NSE EQ/BZ symbols were supplied." });
        return;
      }

      const resolution = await Promise.all(requested.map(async (item) => {
        try {
          const instrument = await findVerifiedRadarCandidate(item.symbol);
          if (String(instrument.series || "").toUpperCase() !== item.series ||
              !["Small Cap", "Mid Cap"].includes(String(instrument.marketCapClass || ""))) {
            throw new Error("Symbol/series is not in the current verified Small/Mid-cap Radar universe.");
          }
          return { ...instrument, name: item.name || instrument.name || item.symbol, resolutionStatus: "verified" };
        } catch (error) {
          return { ...item, resolutionStatus: "unavailable", error: error instanceof Error ? error.message : "NSE instrument resolution failed." };
        }
      }));
      const instruments = resolution.filter((item) => item.resolutionStatus === "verified");
      const output = [];
      let cursor = 0;
      const workers = Array.from({ length: Math.min(4, instruments.length) }, async () => {
        while (cursor < instruments.length) {
          const index = cursor++;
          const instrument = instruments[index];
          try {
            const history = await getNseDailyHistory(instrument.symbol, { forceRefresh: body.refreshDaily === true });
            const performance = buildWatchlistPerformance({ instrument, quote: null, candles: history.candles });
            output[index] = {
              ...performance,
              name: instrument.name || instrument.symbol,
              historySource: history.source,
              historySession: history.sourceTimestamp || performance.sessionDate,
            };
          } catch (error) {
            output[index] = {
              symbol: instrument.symbol,
              series: instrument.series,
              name: instrument.name || instrument.symbol,
              status: "daily_history_unavailable",
              error: error instanceof Error ? error.message : "NSE daily history unavailable.",
            };
          }
        }
      });
      await Promise.all(workers);
      const rows = output.filter(Boolean);
      const afterClose = isAfterNseClose();
      const positiveMovers = rows
        .filter((row) => row.status === "available" && Number.isFinite(row.dailyChangePct) && row.dailyChangePct > 0)
        .sort((a, b) => b.dailyChangePct - a.dailyChangePct)
        .slice(0, 5);
      if (afterClose && body.includeNews === true && positiveMovers.length) {
        const bySymbol = new Map(instruments.map((item) => [item.symbol, item]));
        let newsIndex = 0;
        const newsWorkers = Array.from({ length: Math.min(3, positiveMovers.length) }, async () => {
          while (newsIndex < positiveMovers.length) {
            const row = positiveMovers[newsIndex++];
            const instrument = bySymbol.get(row.symbol);
            row.news = await fetchCompanyNewsForSession({
              symbol: row.symbol,
              companyName: row.name || instrument?.name || row.symbol,
              sessionDate: row.sessionDate,
            });
          }
        });
        await Promise.all(newsWorkers);
      }
      const successfulRows = rows.filter((row) => row.status === "available").length;
      json(res, successfulRows ? 200 : 503, {
        status: successfulRows === rows.length && resolution.length === requested.length ? "connected" : "partial",
        source: "NSE Bhavcopy daily OHLCV",
        capturedAt: new Date().toISOString(),
        afterClose,
        sessionDate: rows.filter((row) => row.status === "available").map((row) => row.sessionDate).sort().at(-1) || null,
        requestedCount: requested.length,
        resolvedCount: instruments.length,
        rows,
        failures: resolution.filter((item) => item.resolutionStatus !== "verified").map((item) => ({
          symbol: item.symbol, series: item.series, error: item.error,
        })),
        quoteStatus: "not_used",
        quoteSource: "NSE Bhavcopy daily OHLCV; no broker or Upstox quotes",
        quoteCapturedAt: null,
        quoteCoveragePct: 0,
        outperformerCount: rows.filter((row) => row.strongMover).length,
        positiveMoverCount: positiveMovers.length,
        newsStatus: afterClose && body.includeNews === true ? "requested_for_top_positive_movers" : "not_requested",
        limitations: [
          "Watchlist performance uses completed NSE daily OHLCV only; no intraday or broker feed is used.",
          "Daily prices are unadjusted for corporate actions; verify splits, bonuses and rights before interpreting multi-session returns.",
          "Daily OHLCV does not provide bid-ask spread, order-book depth, market impact or execution feasibility.",
          "Technical drivers are explanatory observations, not causal attribution or calibrated forecasts.",
          "News search matches are leads to verify, not proof that an announcement caused a price move.",
          "Watchlist search and history are restricted to the current verified Small/Mid-cap NSE EQ/BZ Radar universe.",
        ],
      });
    } catch (error) {
      json(res, 503, {
        status: "data_unavailable",
        source: "NSE Bhavcopy daily OHLCV",
        capturedAt: new Date().toISOString(),
        rows: [],
        error: error instanceof Error ? error.message : "NSE Watchlist performance request failed.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/nse/daily-history") {
    const symbol = String(url.searchParams.get("symbol") || "").trim().toUpperCase();
    if (!/^[A-Z0-9&.-]{1,30}$/.test(symbol)) {
      json(res, 400, { status: "invalid_request", error: "A valid NSE symbol query parameter is required." });
      return;
    }
    try {
      const forceRefresh = url.searchParams.get("refresh") === "1";
      json(res, 200, await getNseDailyHistory(symbol, { forceRefresh }));
    } catch (error) {
      json(res, 503, {
        status: "history_unavailable",
        source: "NSE Bhavcopy MCP",
        symbol,
        timeframe: "1D",
        candles: [],
        error: error instanceof Error ? error.message : "NSE daily history unavailable",
      });
    }
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/analysis/candlestick") {
    try {
      const body = await readJsonBody(req);
      const symbol = String(body?.symbol || "").trim().toUpperCase();
      if (!/^[A-Z0-9&.-]{1,30}$/.test(symbol)) {
        json(res, 400, { status: "invalid_request", error: "A valid NSE symbol is required." });
        return;
      }
      const requestedAsOf = body?.asOf === undefined ? null : String(body.asOf);
      const history = await getNseDailyHistory(symbol, { forceRefresh: false });
      const analysisCandles = requestedAsOf
        ? candlesThroughDate(history.candles, requestedAsOf)
        : history.candles;
      const report = analyzeCandlesticks(symbol, analysisCandles);
      report.source = history.source;
      report.dataMode = history.dataMode;
      report.latestAvailableSession = history.sourceTimestamp;
      report.corporateActionsStatus = history.corporateActionsStatus;
      report.corporateActionsWarning = history.corporateActionsWarning;
      report.priceIntegrityWarnings = [
        ...(history.limitations || []),
        ...(history.unexplainedPriceDiscontinuities || []).map((item) =>
          "Unexplained raw-price discontinuity on " + item.date + " (" + item.changePct + "%); verify corporate actions before interpreting technical levels."
        ),
      ];
      json(res, 200, report);
    } catch (error) {
      const statusCode = error?.statusCode ||
        (error instanceof TypeError || error instanceof RangeError ? 422 : 503);
      json(res, statusCode, {
        status: "analysis_unavailable",
        error: error instanceof Error ? error.message : "Candlestick analysis failed.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/cm-market/snapshot") {
    try {
      const snapshot = await getCmMarketSnapshot();
      json(res, snapshot.status === "connected" ? 200 : 503, snapshot);
    } catch (error) {
      json(res, 503, {
        status: "disconnected",
        source: "NSE CM Market MCP",
        error: error instanceof Error ? error.message : "NSE CM Market feed unavailable",
        receivedAt: new Date().toISOString(),
        universe: { coverage: "unverified", expectedCount: null, retrievedUniqueCount: 0 },
        stocks: [],
        indices: [],
        movers: { gainers: [], losers: [] },
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/trade-filter/snapshot") {
    try {
      const report = await getTradeFilterLiveSnapshot();
      json(res, 200, report);
    } catch (error) {
      json(res, 503, {
        status: "data_unavailable",
        mode: "fail_closed",
        asOf: new Date().toISOString(),
        candidateCount: 0,
        conditionalPaperEligible: 0,
        researchOnly: 0,
        untradeable: 0,
        candidates: [],
        dataLimitations: ["Live Trade Filter failed before assessment; no stock is paper-trade eligible."],
        error: error instanceof Error ? error.message : "Live Trade Filter snapshot failed.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/live/snapshot") {
    try {
      const snapshot = await getSnapshot();
      const statusCode = snapshot.status === "connected" ? 200 : 503;
      json(res, statusCode, snapshot);
    } catch (error) {
      json(res, 503, {
        status: "data_unavailable",
        connected: false,
        source: "NSE CM Market MCP",
        feedMode: "delayed_informational_snapshot",
        capturedAt: new Date().toISOString(),
        asOf: null,
        candidateCount: 0,
        quotesReceived: 0,
        quotes: [],
        error: error instanceof Error ? error.message : "NSE market-data request failed",
      });
    }
    return;
  }

  if (req.method === "GET" && (url.pathname === "/" || !url.pathname.startsWith("/api/"))) {
    await serveStatic(res, url.pathname);
    return;
  }

  json(res, 404, { error: "Not found" });
});

server.listen(PORT, "0.0.0.0", () => {
  console.log("Project Athena dashboard listening on port " + PORT);
});
