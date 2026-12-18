import http from "node:http";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createHash, timingSafeEqual } from "node:crypto";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { selectForecastResearchCandidates, buildFreeResearchSnapshot, buildNativeFocusForecast } from "./live_predictions.js";
import { buildWatchlistPerformance, isAfterCashClose } from "./watchlist_performance.js";
import { fetchCompanyNewsForSession } from "./watchlist_news.js";
import { analyzeCandlesticks, candlesThroughDate } from "./technical_analysis.js";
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
import {
  getUpstoxSyncState,
  ingestUpstoxBatch,
  completeUpstoxIngestion,
  getUpstoxCorpusStatus,
  getUpstoxInstrumentKeysByIsins,
  findUpstoxInstrumentBySymbol,
  searchUpstoxInstruments,
  getUpstoxDailyCandlesByIsin,
  getUpstoxCorporateActionsByIsin,
  exportUpstoxDataset,
} from "./upstox_store.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const DASHBOARD_DIR = path.join(ROOT, "dashboard");
const PORT = Number(process.env.PORT || 3000);
const NSE_MCP_URL = "https://mcp.nseindia.in/cmmkt/mcp";
const NSE_BHAVCOPY_MCP_URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp";
const CACHE_TTL_MS = 60_000;
const CM_MARKET_CACHE_TTL_MS = 120_000;
const MAX_QUOTE_ROWS = 100;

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
const UPSTOX_DAILY_HISTORY_CACHE_TTL_MS = 6 * 60 * 60_000;
const NSE_PROVIDER_HEALTH_CACHE_TTL_MS = 30_000;
let nseProviderHealthCache = null;
let nseProviderHealthCacheAt = 0;
let nseProviderHealthInFlight = null;

const upstoxDailyHistoryCache = new Map();
const upstoxDailyHistoryInFlight = new Map();
let tradeFilterLiveCache = null;
let tradeFilterLiveCacheAt = 0;
let tradeFilterLiveInFlight = null;
const TRADE_FILTER_LIVE_CACHE_TTL_MS = 20_000;

// Upstox internal ingestion auth: the Analytics Token is verified against
// Upstox itself. Only its SHA-256 fingerprint is cached; the token is never
// stored, returned, or written to logs.
let upstoxAuthFingerprint = null;
let upstoxAuthValidatedAt = 0;
const UPSTOX_AUTH_CACHE_TTL_MS = 60 * 60_000;

async function authorizeUpstoxIngestion(req) {
  const authorization = String(req.headers.authorization || "");
  const match = authorization.match(/^Bearer\s+(.+)$/i);
  const token = match?.[1]?.trim() || "";
  if (!token || token.length < 20 || token.length > 4096) return false;
  const fingerprint = createHash("sha256").update(token).digest("hex");
  if (fingerprint === upstoxAuthFingerprint
      && Date.now() - upstoxAuthValidatedAt < UPSTOX_AUTH_CACHE_TTL_MS) return true;
  try {
    const response = await fetch(
      "https://api.upstox.com/v2/fundamentals/INE002A01018/corporate-actions",
      {
        headers: { Accept: "application/json", Authorization: "Bearer " + token },
        signal: AbortSignal.timeout(15_000),
      },
    );
    if (!response.ok) return false;
    const payload = await response.json();
    if (payload?.status !== "success" || !Array.isArray(payload?.data)) return false;
    upstoxAuthFingerprint = fingerprint;
    upstoxAuthValidatedAt = Date.now();
    return true;
  } catch {
    return false;
  }
}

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
  const raw = await fs.readFile(path.join(DASHBOARD_DIR, "dashboard_data.json"), "utf8");
  const dashboard = JSON.parse(raw);
  const seen = new Set();
  const candidates = (Array.isArray(dashboard.radar) ? dashboard.radar : [])
    .filter((row) =>
      String(row?.series || "").toUpperCase() === "EQ" &&
      row?.assetClass === "Equity" &&
      ["Small Cap", "Mid Cap"].includes(String(row?.marketCapClass || "")) &&
      /^INE[A-Z0-9]{9}$/.test(String(row?.isin || ""))
    )
    .filter((row) => {
      const isin = String(row.isin).toUpperCase();
      if (seen.has(isin)) return false;
      seen.add(isin);
      return true;
    })
    .map((row) => ({
      symbol: String(row.symbol || "").toUpperCase(),
      isin: String(row.isin || "").toUpperCase(),
      series: "EQ",
      name: row.name || row.companyName || row.symbol,
      marketCapClass: row.marketCapClass,
    }));
  if (!candidates.length) {
    throw new Error("The AMFI Small/Mid EQ Radar contains no valid ISIN-mapped instruments.");
  }
  const market = await fetchUpstoxWatchlistQuotes(candidates);
  const capByIsin = new Map(candidates.map((row) => [row.isin, row.marketCapClass]));
  const quotes = (market.stocks || []).map((row) => ({
    ...row,
    marketCapClass: capByIsin.get(row.isin) || null,
    assetClass: "Equity",
  })).sort((a, b) => Number(b.changePct || 0) - Number(a.changePct || 0));
  const gainers = quotes.filter((row) => Number(row.changePct) > 0).slice(0, 20);
  const losers = quotes.filter((row) => Number(row.changePct) < 0)
    .sort((a, b) => Number(a.changePct) - Number(b.changePct)).slice(0, 20);
  return {
    status: market.status,
    connected: market.status === "connected",
    source: "Upstox Full Market Quotes V3",
    feedMode: "private_request_time_snapshot",
    delayNote: "Request-time Upstox quote snapshot. Feed age and last-trade age are checked separately; a quote is not a guaranteed fill.",
    asOf: market.receivedAt,
    receivedAt: market.receivedAt,
    upstreamTimestampAvailable: quotes.some((row) => Boolean(row.sourceTimestamp)),
    universe: "AMFI Small Cap + Mid Cap EQ; only instruments present in the private Upstox corpus",
    cacheTtlSeconds: CACHE_TTL_MS / 1000,
    expectedUniverseCount: candidates.length,
    retrievedUniqueCount: quotes.length,
    missingInstrumentCount: market.missingSymbols?.length || 0,
    feedFreshness: market.feedFreshness,
    quotes: quotes.slice(0, MAX_QUOTE_ROWS),
    stocks: quotes,
    movers: { gainers, losers },
    indices: [],
    missingSymbols: market.missingSymbols || [],
    quoteFailures: market.quoteFailures || [],
    limitations: [
      "Upstox market data is restricted to the account holder's private use; do not redistribute or show it to other users.",
      "Only instruments present in the authenticated Upstox private corpus can be quoted.",
      "Stale or missing quote values remain stale/null and are never substituted with Upstox data.",
      "A quote snapshot is not a guaranteed fill. Paper-trade admission remains a separate fail-closed gate.",
    ],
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


async function getTradeFilterLiveSnapshot() {
  // Upstox private research mode: delayed CM Market snapshots are display-only and
  // do not provide execution-grade order-book depth or verified private-use rights.
  // Keep paper-trade admission fail-closed; delayed exchange snapshots are not execution evidence.
  return {
    status: "not_certified",
    mode: "fail_closed",
    source: "Upstox private research mode",
    asOf: new Date().toISOString(),
    candidateCount: 0,
    conditionalPaperEligible: 0,
    researchOnly: 0,
    untradeable: 0,
    candidates: [],
    feed: {
      status: "not_queried",
      source: "Upstox Full Market Quotes V3",
      asOf: null,
      quotesReceived: 0,
      error: null,
    },
    dataLimitations: [
      "Upstox Full Market Quotes V3 quotes are delayed informational snapshots, not execution-grade order-book depth.",
      "Upstox quotes are private and paper-trade admission remains separately gated.",
      "Paper-trade admission remains disabled until a rights-verified, execution-grade Upstox data source and all trade-filter inputs are available.",
    ],
  };
}

async function getCmMarketSnapshot() {
  return getSnapshot();
}


async function fetchUpstoxWatchlistQuotes(candidates) {
  const token = String(process.env.UPSTOX_ANALYTICS_TOKEN || "").trim();
  if (!token) throw new Error("Upstox Analytics Token is not configured on the private dashboard service.");
  const receivedAt = new Date().toISOString();
  const instruments = await getUpstoxInstrumentKeysByIsins(candidates.map((row) => row.isin));
  const instrumentByKey = new Map(instruments.map((row) => [row.instrumentKey, row]));
  const instrumentByIsin = new Map(instruments.map((row) => [row.isin, row]));
  const instrumentKeys = instruments.map((row) => row.instrumentKey);
  const missingSymbols = candidates
    .filter((row) => !instrumentByIsin.has(row.isin))
    .map((row) => row.symbol);
  if (!instrumentKeys.length) {
    return {
      status: "data_unavailable",
      source: "Upstox Full Market Quotes V3",
      receivedAt,
      stocks: [],
      missingSymbols,
      quoteFailures: [],
      feedFreshness: {
        quoteCount: 0, freshQuoteCount: 0, staleQuoteCount: 0,
        missingInstrumentCount: missingSymbols.length,
      },
    };
  }

  const chunks = [];
  for (let i = 0; i < instrumentKeys.length; i += 500) {
    chunks.push(instrumentKeys.slice(i, i + 500));
  }
  const quotePayloads = await Promise.all(chunks.map(async (keys) => {
    const query = new URLSearchParams({ instrument_key: keys.join(",") });
    const response = await fetch(
      "https://api.upstox.com/v3/market-quote/quotes?" + query.toString(),
      {
        headers: { Accept: "application/json", Authorization: "Bearer " + token },
        signal: AbortSignal.timeout(15_000),
      },
    );
    if (!response.ok) {
      let detail = "";
      try {
        const errorPayload = await response.json();
        detail = String(errorPayload?.errors?.[0]?.message || errorPayload?.message || errorPayload?.status || "");
      } catch {}
      throw new Error("Upstox Full Market Quotes V3 returned HTTP " + response.status +
        (detail ? ": " + detail.slice(0, 180) : ""));
    }
    const payload = await response.json();
    if (payload?.status !== "success" || !payload?.data || typeof payload.data !== "object") {
      throw new Error("Upstox Full Market Quotes V3 returned an invalid quote payload.");
    }
    return payload.data;
  }));

  const now = Date.now();
  const stocks = [];
  const quoteFailures = [];
  const seenIsins = new Set();
  for (const quoteData of quotePayloads) {
    for (const [responseKey, quote] of Object.entries(quoteData)) {
    const instrumentToken = String(quote?.instrument_token || responseKey.replace(":", "|"));
    const instrument = instrumentByKey.get(instrumentToken);
    if (!instrument) continue;
    seenIsins.add(instrument.isin);

    const ltp = Number(quote.last_price);
    const previousClose = Number(quote.prev_close_price ?? quote.ohlc?.close);
    const timestamp = quote.timestamp ? new Date(quote.timestamp) : null;
    const lastTradeMs = Number(quote.last_trade_time);
    const lastTradeDate = Number.isFinite(lastTradeMs) && lastTradeMs > 0
      ? new Date(lastTradeMs) : null;
    const quoteAgeSeconds = timestamp && Number.isFinite(timestamp.getTime())
      ? Math.max(0, (now - timestamp.getTime()) / 1000) : null;
    const lastTradeAgeSeconds = lastTradeDate && Number.isFinite(lastTradeDate.getTime())
      ? Math.max(0, (now - lastTradeDate.getTime()) / 1000) : null;
    const buy = Array.isArray(quote.depth?.buy) ? quote.depth.buy : [];
    const sell = Array.isArray(quote.depth?.sell) ? quote.depth.sell : [];
    const bestBid = buy.find((level) => Number(level?.price) > 0 && Number(level?.quantity) > 0) || null;
    const bestAsk = sell.find((level) => Number(level?.price) > 0 && Number(level?.quantity) > 0) || null;
    const depthAvailable = Boolean(bestBid && bestAsk);
    const bidPrice = bestBid ? Number(bestBid.price) : null;
    const askPrice = bestAsk ? Number(bestAsk.price) : null;
    const spreadPct = depthAvailable && bidPrice + askPrice > 0
      ? ((askPrice - bidPrice) / ((askPrice + bidPrice) / 2)) * 100 : null;
    const quoteFresh = Number.isFinite(ltp) && ltp > 0 &&
      quoteAgeSeconds !== null && quoteAgeSeconds <= 120 &&
      lastTradeAgeSeconds !== null && lastTradeAgeSeconds <= 120 &&
      depthAvailable;
    stocks.push({
      isin: instrument.isin,
      symbol: instrument.symbol,
      series: "EQ",
      ltp: Number.isFinite(ltp) && ltp > 0 ? ltp : null,
      open: Number(quote.ohlc?.open) || null,
      high: Number(quote.ohlc?.high) || null,
      low: Number(quote.ohlc?.low) || null,
      previousClose: Number.isFinite(previousClose) && previousClose > 0 ? previousClose : null,
      changePct: Number.isFinite(ltp) && ltp > 0 && Number.isFinite(previousClose) && previousClose > 0
        ? ((ltp / previousClose) - 1) * 100 : null,
      volume: Number.isFinite(Number(quote.volume)) ? Number(quote.volume) : null,
      sourceTimestamp: timestamp && Number.isFinite(timestamp.getTime()) ? timestamp.toISOString() : null,
      receivedAt,
      lastTradeTime: lastTradeDate && Number.isFinite(lastTradeDate.getTime()) ? lastTradeDate.toISOString() : null,
      quoteAgeSeconds,
      lastTradeAgeSeconds,
      depthAvailable,
      bestBid: bidPrice,
      bestAsk: askPrice,
      spreadPct,
      quoteFresh,
    });
    }
  }

  const freshQuoteCount = stocks.filter((row) => row.quoteFresh).length;
  const staleQuoteCount = stocks.filter((row) => row.ltp !== null && !row.quoteFresh).length;
  for (const instrument of instruments) {
    if (!seenIsins.has(instrument.isin)) quoteFailures.push({
      symbol: instrument.symbol,
      reason: "Upstox returned no quote for the requested instrument.",
    });
  }
  return {
    status: freshQuoteCount > 0 ? "connected" : stocks.length ? "stale" : "data_unavailable",
    source: "Upstox Full Market Quotes V3",
    receivedAt,
    stocks,
    missingSymbols,
    quoteFailures,
    feedFreshness: {
      quoteCount: stocks.filter((row) => row.ltp !== null).length,
      freshQuoteCount,
      staleQuoteCount,
      missingInstrumentCount: missingSymbols.length,
      missingQuoteCount: quoteFailures.length,
      maxQuoteAgeSeconds: stocks.reduce((max, row) =>
        row.quoteAgeSeconds === null ? max : Math.max(max, row.quoteAgeSeconds), 0),
      maxLastTradeAgeSeconds: stocks.reduce((max, row) =>
        row.lastTradeAgeSeconds === null ? max : Math.max(max, row.lastTradeAgeSeconds), 0),
    },
  };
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
    const market = await fetchUpstoxWatchlistQuotes(candidates);
    const snapshot = buildFreeResearchSnapshot({
      candidates,
      stocks: Array.isArray(market.stocks) ? market.stocks : [],
      forecast,
      receivedAt: market.receivedAt || new Date().toISOString(),
      feedFreshness: market.feedFreshness || null,
    });
    snapshot.source = market.source || "Upstox Full Market Quotes V3";
    snapshot.status = market.status;
    snapshot.sourceStatus = market.status;
    snapshot.providerStatus = market.status;
    snapshot.dataMode = "private_upstox_live_snapshot";
    snapshot.expectedDelay = "Request-time Upstox V3 quote snapshot; quote-feed age and last-trade age are checked separately.";
    snapshot.error = market.error || null;
    snapshot.feedFreshness = market.feedFreshness || snapshot.feedFreshness;
    snapshot.missingSymbols = market.missingSymbols || undefined;
    snapshot.quoteFailures = market.quoteFailures || undefined;
    snapshot.freshQuotesReceived = market.feedFreshness?.freshQuoteCount || 0;
    snapshot.signalPolicy = "Upstox quotes are private, display-only snapshots. They do not feed back into discovery ranking, model training or paper-trade admission. Quote freshness and order-book checks remain separate fail-closed gates.";
    snapshot.limitations = [
      "Upstox market data is restricted to this account holder's private use and must not be redistributed or shown to other users.",
      "A quote snapshot is not a guaranteed fill. Top-five depth is informational and paper-trade admission remains a separate gate.",
      "A quote is considered fresh only when both feed timestamp and last-trade timestamp are within 120 seconds and a two-sided top-of-book is present.",
      "Stale or missing quote values remain visible as stale/null and are never substituted with NSE cache data.",
      "The focus list is a research ranking, not a calibrated prediction or a paper-trade approval.",
    ];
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
  const instrument = await findUpstoxInstrumentBySymbol(symbol);
  const eligible = instrument.memberships.some((item) =>
    item && ["Small Cap", "Mid Cap"].includes(String(item.market_cap_class || item.marketCapClass || item.category || ""))
  );
  if (!eligible) {
    throw new Error("Instrument has no verified point-in-time Small/Mid-cap AMFI membership in the synced Upstox universe.");
  }
  return { ...instrument, series: "EQ", marketCapClass: "Point-in-time AMFI verified" };
}

async function getUpstoxProviderHealth() {
  const corpus = await getUpstoxCorpusStatus();
  const tokenConfigured = Boolean(String(process.env.UPSTOX_ANALYTICS_TOKEN || "").trim());
  const connected = tokenConfigured && ["complete", "partial"].includes(String(corpus.status || ""));
  return {
    checkedAt: new Date().toISOString(),
    overallStatus: connected ? (corpus.status === "complete" ? "connected" : "degraded") : "unavailable",
    providers: {
      upstox: {
        transport: tokenConfigured ? "credential_configured" : "credential_missing",
        corpusStatus: corpus.status || "not_started",
        latestSession: corpus.toDate || null,
        matchedInstruments: corpus.matchedInstruments ?? null,
        processedInstruments: corpus.processedInstruments ?? null,
        missingInstruments: corpus.missingInstruments ?? null,
        candleRows: corpus.candleRows ?? null,
        corporateActionRows: corpus.corporateActionRows ?? null,
        privateOnly: true,
      },
    },
  };
}

async function getUpstoxDailyHistory(symbol, { forceRefresh = false } = {}) {
  const key = String(symbol || "").trim().toUpperCase();
  const now = Date.now();
  const cached = upstoxDailyHistoryCache.get(key);
  if (!forceRefresh && cached && now - cached.at < UPSTOX_DAILY_HISTORY_CACHE_TTL_MS) {
    return { ...cached.value, cached: true };
  }
  const pending = upstoxDailyHistoryInFlight.get(key);
  if (pending) return pending;
  const request = (async () => {
    const candidate = await findVerifiedRadarCandidate(key);
    const [candles, actions, corpus] = await Promise.all([
      getUpstoxDailyCandlesByIsin(candidate.isin, 600),
      getUpstoxCorporateActionsByIsin(candidate.isin),
      getUpstoxCorpusStatus(),
    ]);
    if (!Array.isArray(candles) || !candles.length) {
      throw new Error("No Upstox historical candles are stored for this instrument yet.");
    }
    const latest = candles[candles.length - 1];
    const value = {
      status: "available",
      symbol: candidate.symbol,
      series: "EQ",
      isin: candidate.isin,
      source: "Upstox Historical Candle V3 · private Neon cache",
      dataMode: "private_upstox_historical",
      sourceTimestamp: latest.date,
      candles,
      corporateActions: actions.map((row) => ({
        eventName: row.event_name,
        effectiveDate: row.effective_date,
        amount: row.amount,
        ratio: row.ratio,
      })),
      corporateActionsStatus: actions.length
        ? "provider_events_available_unverified"
        : "no_provider_events_returned_unverified",
      corporateActionsWarning:
        "Upstox corporate-action responses do not attest complete historical coverage or ratio direction. Candles remain raw and unadjusted.",
      limitations: [
        "Historical OHLCV is sourced only from Upstox Historical Candle V3.",
        "Corporate-action events are sourced only from Upstox Fundamentals; completeness and adjustment semantics are not certified.",
        "Raw candles are not adjusted. Multi-session returns spanning corporate actions must not be treated as adjusted performance.",
        "This market data is restricted to the account holder's private use and must not be redistributed or shown to other users.",
      ],
      unexplainedPriceDiscontinuities: [],
      corpusStatus: corpus.status || "unknown",
      cached: false,
    };
    upstoxDailyHistoryCache.set(key, { at: Date.now(), value });
    return value;
  })();
  upstoxDailyHistoryInFlight.set(key, request);
  try {
    return await request;
  } finally {
    if (upstoxDailyHistoryInFlight.get(key) === request) {
      upstoxDailyHistoryInFlight.delete(key);
    }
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
  if (url.pathname === "/health") {
    json(res, 200, { ok: true, service: "project-athena-dashboard" });
    return;
  }

  // Public, read-only provider diagnostic. It exposes connectivity and cache
  // health only; it never returns stock data, credentials or dashboard content.
  if (url.pathname === "/health/market-data") {
    try {
      json(res, 200, await getUpstoxProviderHealth());
    } catch (error) {
      json(res, 200, {
        checkedAt: new Date().toISOString(),
        overallStatus: "degraded",
        error: error instanceof Error ? error.message : "Market-data health probe failed",
      });
    }
    return;
  }



  // Private Upstox corpus bridge. The bearer is the Analytics Token itself,
  // revalidated against Upstox; all data remains in the authenticated Neon DB.
  if (url.pathname.startsWith("/api/internal/upstox/")) {
    if (!["GET", "POST"].includes(req.method || "")) {
      json(res, 405, { status: "method_not_allowed" });
      return;
    }
    if (!await authorizeUpstoxIngestion(req)) {
      json(res, 401, { status: "unauthorized", error: "A valid Upstox Analytics Token is required." });
      return;
    }
    try {
      if (req.method === "GET" && url.pathname === "/api/internal/upstox/sync-state") {
        const [syncState, corpus] = await Promise.all([
          getUpstoxSyncState(),
          getUpstoxCorpusStatus(),
        ]);
        const dataRightsConfirmed = ["true", "1", "yes", "confirmed"].includes(
          String(process.env.UPSTOX_PRIVATE_DATA_RIGHTS_CONFIRMED || "").trim().toLowerCase()
        );
        json(res, 200, { status: "connected", syncState, corpus, dataRightsConfirmed });
        return;
      }
      if (req.method === "POST" && url.pathname === "/api/internal/upstox/ingest") {
        const body = await readJsonBody(req, 5_000_000);
        const result = await ingestUpstoxBatch(body);
        json(res, 200, { status: "stored", ...result });
        return;
      }
      if (req.method === "POST" && url.pathname === "/api/internal/upstox/complete") {
        const body = await readJsonBody(req, 1_000_000);
        const result = await completeUpstoxIngestion(body);
        json(res, 200, result);
        return;
      }
      if (req.method === "GET" && url.pathname === "/api/internal/upstox/export") {
        const kind = String(url.searchParams.get("kind") || "");
        const offset = Number(url.searchParams.get("offset") || 0);
        const limit = Number(url.searchParams.get("limit") || 5000);
        const result = await exportUpstoxDataset({
          kind,
          fromDate: url.searchParams.get("fromDate"),
          toDate: url.searchParams.get("toDate"),
          offset,
          limit,
          cursorDate: url.searchParams.get("cursorDate"),
          cursorIsin: url.searchParams.get("cursorIsin"),
          includeTotal: url.searchParams.get("includeTotal") !== "false",
        });
        json(res, 200, { status: "exported", ...result });
        return;
      }
      json(res, 404, { status: "not_found" });
    } catch (error) {
      json(res, error instanceof TypeError ? 400 : 503, {
        status: "upstox_private_ingestion_failed",
        error: error instanceof Error ? error.message : "Private Upstox ingestion failed.",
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
      if (!isAfterCashClose()) {
        await finishWatchlistJobRun(runId, { status: "skipped_before_close", details: { reason: "cash session has not closed." } });
        json(res, 409, { status: "skipped_before_close", message: "The Cash-equity session has not closed yet." });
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
      const performanceResponse = await fetch("http://127.0.0.1:" + PORT + "/api/upstox/watchlist-performance", {
        method: "POST",
        headers: { Authorization: basicAuth, "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ items, refreshDaily: true, includeNews: true }),
        signal: AbortSignal.timeout(8 * 60 * 1000),
      });
      const report = await performanceResponse.json().catch(() => ({}));
      if (!performanceResponse.ok && !Array.isArray(report.rows)) {
        throw new Error(report.error || "The Upstox Watchlist performance analysis failed.");
      }
      if (report.afterClose !== true || !/^\d{4}-\d{2}-\d{2}$/.test(String(report.sessionDate || ""))) {
        throw new Error("The provider did not return a verified completed cash-equity session date.");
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
          message: "This cash-equity session already has a saved review; no duplicate was created.",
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
    json(res, 503, {
      engine: "athena_upstox_research_monitor",
      status: "data_unavailable",
      source: "Upstox private historical corpus",
      providerStatus: "upstox_corpus_only",
      candidateSource: "Awaiting a validated Upstox-only frozen discovery cohort",
      candidateCount: 0, quotesReceived: 0, rows: [],
      error: "NSE-derived discovery snapshots are disabled. The Upstox-only discovery cohort will be published after the private corpus and chronological validation gates pass.",
      limitations: ["No NSE prices, quotes, archives or cached snapshots are used.", "No fitted-model predictions or paper-trade admissions are published until the Upstox-only training gate passes."]
    });
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/live/free-research-legacy-disabled") {
    const requestedLimit = Number.parseInt(url.searchParams.get("limit") || "10", 10);
    const limit = Number.isFinite(requestedLimit) ? Math.max(1, Math.min(15, requestedLimit)) : 10;
    try {
      // The Upstox Monitor follows Athena's native, risk-adjusted daily focus list.
      // The pointer is accepted only when it matches the same-day shadow snapshot.
      // The assistant forecast supplies the next cash-equity target session and model status,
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
      json(res, 503, {
        engine: "athena_native_focus_market_monitor_v4",
        status: "data_unavailable",
        source: "Upstox Full Market Quotes V3",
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
        signalPolicy: "The Upstox Monitor uses only the current validated native focus list; it does not fall back to historical Radar or a stale assistant list.",
        error: error instanceof Error ? error.message : "Current native focus market snapshot unavailable",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/upstox/instruments") {
    const query = String(url.searchParams.get("query") || "").trim().toUpperCase();
    const limit = Math.max(1, Math.min(30, Number(url.searchParams.get("limit") || 20)));
    if (query.length < 1 || query.length > 40) {
      json(res, 400, { status: "invalid_request", error: "Provide a short Upstox symbol or company-name search." });
      return;
    }
    try {
      const instruments = await searchUpstoxInstruments(query, limit);
      json(res, 200, {
        status: "available",
        source: "Upstox instrument master + point-in-time AMFI membership",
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

  if (req.method === "POST" && url.pathname === "/api/upstox/watchlist-performance") {
    try {
      const body = await readJsonBody(req, 65_536);
      if (!Array.isArray(body?.items) || body.items.length < 1 || body.items.length > 100) {
        json(res, 400, { status: "invalid_request", error: "Provide between 1 and 100 saved Small/Mid-cap Radar stocks." });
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
        json(res, 400, { status: "invalid_request", error: "No valid Small/Mid-cap EQ symbols were supplied." });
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
          return { ...item, resolutionStatus: "unavailable", error: error instanceof Error ? error.message : "Upstox instrument resolution failed." };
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
            const history = await getUpstoxDailyHistory(instrument.symbol, { forceRefresh: body.refreshDaily === true });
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
              error: error instanceof Error ? error.message : "Upstox daily history unavailable.",
            };
          }
        }
      });
      await Promise.all(workers);
      const rows = output.filter(Boolean);
      const afterClose = isAfterCashClose();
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
        source: "Upstox Historical Candle V3",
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
        quoteSource: "Upstox Historical Candle V3; no broker quotes",
        quoteCapturedAt: null,
        quoteCoveragePct: 0,
        outperformerCount: rows.filter((row) => row.strongMover).length,
        positiveMoverCount: positiveMovers.length,
        newsStatus: afterClose && body.includeNews === true ? "requested_for_top_positive_movers" : "not_requested",
        limitations: [
          "Watchlist performance uses completed Upstox daily OHLCV only; no intraday or broker feed is used.",
          "Daily prices are unadjusted for corporate actions; verify splits, bonuses and rights before interpreting multi-session returns.",
          "Daily OHLCV does not provide bid-ask spread, order-book depth, market impact or execution feasibility.",
          "Technical drivers are explanatory observations, not causal attribution or calibrated forecasts.",
          "News search matches are leads to verify, not proof that an announcement caused a price move.",
          "Watchlist search and history are restricted to the current Upstox-synced Small/Mid-cap EQ universe.",
        ],
      });
    } catch (error) {
      json(res, 503, {
        status: "data_unavailable",
        source: "Upstox Historical Candle V3",
        capturedAt: new Date().toISOString(),
        rows: [],
        error: error instanceof Error ? error.message : "Upstox Watchlist performance request failed.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/upstox/daily-history") {
    const symbol = String(url.searchParams.get("symbol") || "").trim().toUpperCase();
    if (!/^[A-Z0-9&.-]{1,30}$/.test(symbol)) {
      json(res, 400, { status: "invalid_request", error: "A valid Upstox symbol query parameter is required." });
      return;
    }
    try {
      const forceRefresh = url.searchParams.get("refresh") === "1";
      json(res, 200, await getUpstoxDailyHistory(symbol, { forceRefresh }));
    } catch (error) {
      json(res, 503, {
        status: "history_unavailable",
        source: "Upstox Historical Candle V3",
        symbol,
        timeframe: "1D",
        candles: [],
        error: error instanceof Error ? error.message : "Upstox daily history unavailable",
      });
    }
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/analysis/candlestick") {
    try {
      const body = await readJsonBody(req);
      const symbol = String(body?.symbol || "").trim().toUpperCase();
      if (!/^[A-Z0-9&.-]{1,30}$/.test(symbol)) {
        json(res, 400, { status: "invalid_request", error: "A valid Upstox symbol is required." });
        return;
      }
      const requestedAsOf = body?.asOf === undefined ? null : String(body.asOf);
      const history = await getUpstoxDailyHistory(symbol, { forceRefresh: false });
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
      const items = await listWatchlistItems();
      const candidates = await Promise.all(items.map(async item => {
        try { return { ...await findVerifiedRadarCandidate(item.symbol), name: item.name || item.symbol }; }
        catch { return null; }
      }));
      const valid = candidates.filter(Boolean);
      const snapshot = await fetchUpstoxWatchlistQuotes(valid);
      json(res, snapshot.status === "connected" ? 200 : 503, {
        ...snapshot, quotes: snapshot.stocks || [], quotesReceived: snapshot.stocks?.length || 0,
        candidateCount: valid.length, capturedAt: snapshot.receivedAt,
        source: "Upstox Full Market Quotes V3", feedMode: "private_account_snapshot",
      });
    } catch (error) {
      json(res, 503, { status: "data_unavailable", source: "Upstox Full Market Quotes V3",
        error: error instanceof Error ? error.message : "Upstox quote snapshot unavailable",
        receivedAt: new Date().toISOString(), quotes: [], stocks: [], candidateCount: 0, quotesReceived: 0 });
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
      const items = await listWatchlistItems();
      const candidates = await Promise.all(items.map(async item => {
        try { return { ...await findVerifiedRadarCandidate(item.symbol), name: item.name || item.symbol }; }
        catch { return null; }
      }));
      const valid = candidates.filter(Boolean);
      const snapshot = await fetchUpstoxWatchlistQuotes(valid);
      json(res, snapshot.status === "connected" ? 200 : 503, {
        ...snapshot, quotes: snapshot.stocks || [], quotesReceived: snapshot.stocks?.length || 0,
        candidateCount: valid.length, capturedAt: snapshot.receivedAt,
        source: "Upstox Full Market Quotes V3", feedMode: "private_account_snapshot",
      });
    } catch (error) {
      json(res, 503, { status: "data_unavailable", connected: false,
        source: "Upstox Full Market Quotes V3", feedMode: "private_account_snapshot",
        capturedAt: new Date().toISOString(), asOf: null, candidateCount: 0,
        quotesReceived: 0, quotes: [], stocks: [],
        error: error instanceof Error ? error.message : "Upstox market-data request failed" });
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
