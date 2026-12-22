import http from "node:http";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createHash, timingSafeEqual } from "node:crypto";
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
  saveUpstoxResearchReport,
  getUpstoxResearchReport,
  getFundamentalResearchReport,
} from "./upstox_store.js";
import { getNseCashMarketState } from "./nse_market_session.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const DASHBOARD_DIR = path.join(ROOT, "dashboard");
const PORT = Number(process.env.PORT || 3000);

const UPSTOX_DAILY_HISTORY_CACHE_TTL_MS = 6 * 60 * 60_000;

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

async function getTradeFilterLiveSnapshot() {
  // Upstox private research mode: request-time quote snapshots are informational only and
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

async function findVerifiedUpstoxCandidate(symbol) {
  const instrument = await findUpstoxInstrumentBySymbol(symbol);
  if (!instrument.currentMembership || !["Small Cap", "Mid Cap"].includes(instrument.marketCapClass)) {
    throw new Error("Instrument has no currently valid point-in-time Small/Mid-cap AMFI membership in the synced Upstox universe.");
  }
  return { ...instrument, series: "EQ" };
}

async function getUpstoxProviderHealth() {
  const corpus = await getUpstoxCorpusStatus();
  const hasStoredHistory = Number(corpus.candleRows || 0) > 0;
  const usableCorpusState = ["complete", "partial"].includes(String(corpus.status || ""));
  const overallStatus = usableCorpusState && hasStoredHistory
    ? (corpus.status === "complete" ? "connected" : "degraded")
    : "unavailable";
  const manifest = corpus.manifest && typeof corpus.manifest === "object" ? corpus.manifest : {};
  const unsupportedLegacyIsinKeys = Number(manifest.legacy_isin_key_permanent_400_skipped || 0);
  const unsupportedSuspendedMasterKeys = Number(manifest.suspended_master_nse_eq_unsupported_400_skipped || 0);
  return {
    checkedAt: new Date().toISOString(),
    overallStatus,
    providers: {
      upstox: {
        // Render is the private data store and ingestion bridge. The bearer
        // token is sent by the ingestion runner and validated per request;
        // this service intentionally does not need a second copy of it.
        transport: "request_scoped_bearer_auth",
        credentialState: "validated_on_ingestion_requests",
        credentialStoredOnDashboard: false,
        corpusStatus: corpus.status || "not_started",
        firstSession: corpus.fromDate || null,
        latestSession: corpus.latestSession || corpus.toDate || null,
        matchedInstruments: corpus.matchedInstruments ?? null,
        processedInstruments: corpus.processedInstruments ?? null,
        missingInstruments: corpus.missingInstruments ?? null,
        universeInstruments: corpus.universeInstruments ?? null,
        historyCoveragePct: corpus.historyCoveragePct ?? null,
        storedInstruments: corpus.storedInstruments ?? null,
        instrumentsWithHistory: corpus.instrumentsWithHistory ?? null,
        instrumentsWithoutHistory: corpus.instrumentsWithoutHistory ?? null,
        supersededNoHistoryInstrumentRows: corpus.supersededInstrumentRowsWithoutHistory ?? 0,
        verifiedSuccessorIsinMappings: corpus.successorIsinMappings ?? 0,
        unsupportedHistoricalInstruments: {
          total: unsupportedLegacyIsinKeys + unsupportedSuspendedMasterKeys,
          legacyIsinKeys: unsupportedLegacyIsinKeys,
          suspendedMasterNseEqKeys: unsupportedSuspendedMasterKeys,
          providerErrorCode: "UDAPI100011",
          reason: "Upstox does not recognise these historical instrument keys; they are excluded rather than represented as extracted.",
        },
        candleRows: corpus.candleRows ?? 0,
        corporateActionRows: corpus.corporateActionRows ?? 0,
        corporateActionInstrumentCount: corpus.corporateActionInstrumentCount ?? 0,
        firstCorporateActionDate: corpus.firstCorporateActionDate ?? null,
        latestCorporateActionDate: corpus.latestCorporateActionDate ?? null,
        latestRun: corpus.latestRun ?? null,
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
    const candidate = await findVerifiedUpstoxCandidate(key);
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
      if (!html.includes('src="upstox_status.js"')) {
        html = html.replace("</body>", '<script src="upstox_status.js" defer></script></body>');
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
      json(res, 200, { ...await getUpstoxProviderHealth(), marketSession: getNseCashMarketState() });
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
      if (req.method === "POST" && url.pathname === "/api/internal/upstox/research-report") {
        const body = await readJsonBody(req, 1_000_000);
        const result = await saveUpstoxResearchReport(body);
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
      const safeDiagnostic = error instanceof TypeError
        ? error.message
        : (error && typeof error.code === "string" ? "database_code:" + error.code : (error?.name || "Error"));
      console.error("[athena-upstox-private-ingestion]", String(safeDiagnostic).slice(0, 180));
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

  // Lightweight authenticated session probe for the native Android client.
  // It deliberately avoids Neon so credentials can be checked during DB outages.
  if (req.method === "GET" && url.pathname === "/api/mobile/session") {
    json(res, 200, {
      status: "authenticated",
      service: "project-athena-dashboard",
      apiVersion: 1,
      authenticatedAt: new Date().toISOString(),
    });
    return;
  }




  if (req.method === "GET" && url.pathname === "/api/upstox/research-report") {
    try {
      const [report, corpus] = await Promise.all([
        getUpstoxResearchReport(),
        getUpstoxCorpusStatus(),
      ]);
      let base = {};
      try {
        base = JSON.parse(await fs.readFile(path.join(DASHBOARD_DIR, "model_performance.json"), "utf8"));
      } catch {}
      base.marketData = {
        ...(base.marketData || {}),
        activeProvider: "UPSTOX",
        providerMode: "private_only",
        historySource: "Upstox Historical Candle V3",
        liveQuoteSource: "Upstox Full Market Quotes V3",
        latest_session: corpus.toDate || base.marketData?.latest_session || null,
        ingestionStatus: String(corpus.status || "unknown").toUpperCase(),
        sessions: Number(report?.walkForward?.sessions || 0),
        panelRows: Number(report?.trainingRows || 0),
        pointInTimeUniverse: {
          status: report?.universeCoverage?.status || "mapped_upstox_pit_cohort",
          unmatchedHistoricalIsins: Number(report?.universeCoverage?.unresolvedInstruments || corpus.missingInstruments || 0)
        },
        matchedInstruments: Number(corpus.matchedInstruments || 0),
        processedInstruments: Number(corpus.processedInstruments || 0),
        missingInstruments: Number(corpus.missingInstruments || 0),
        candleRows: Number(corpus.candleRows || 0),
        corporateActionRows: Number(corpus.corporateActionRows || 0),
        storage: "Private Neon PostgreSQL",
      };
      base.modelChallenger = report || {
        status: "not_started",
        trainingStarted: false,
        releaseReady: false,
        probabilitiesAllowed: false,
        predictedReturnsAllowed: false,
        topCandidates: [],
      };
      base.status = report ? "available" : "research_rank_not_started";
      json(res, 200, base);
    } catch (error) {
      json(res, 503, {
        status: "research_report_unavailable",
        error: error instanceof Error ? error.message : "Private Upstox research report could not be loaded.",
      });
    }
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/fundamental/research-report") {
    try {
      const report = await getFundamentalResearchReport();
      json(res, 200, {
        status: report ? "pilot_shadow_only" : "not_started",
        report,
      });
    } catch (error) {
      json(res, 503, {
        status: "fundamental_report_unavailable",
        error: error instanceof Error ? error.message : "Private fundamental research report could not be loaded.",
      });
    }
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
    try {
      const report = await getUpstoxResearchReport();
      if (!report || report.status !== "research_rank_only" || !Array.isArray(report.topCandidates)) {
        json(res, 200, {
          engine: "athena_upstox_research_monitor", status: "no_candidates",
          source: "Upstox Full Market Quotes V3", providerStatus: "upstox_corpus_only",
          candidateSource: "Private Upstox intraday ranker",
          candidateCount: 0, quotesReceived: 0, rows: [], paperTradeCandidateCount: 0,
          limitations: ["Only privately stored Upstox research rankings are displayed.",
            "No probabilities, predicted returns or paper-entry admissions are generated."]
        });
        return;
      }
      const ranked = report.topCandidates.slice(0, 5);
      const resolutions = await Promise.all(ranked.map(async (candidate) => {
        try {
          const instrument = await findVerifiedUpstoxCandidate(candidate.symbol);
          return { candidate, instrument: { ...instrument, rank: candidate.rank,
            rankScore: candidate.rankScore, marketCapClass: candidate.marketCapClass }, error: null };
        } catch (error) {
          return { candidate, instrument: null,
            error: error instanceof Error ? error.message : "Candidate failed current Upstox cohort validation." };
        }
      }));
      const instruments = resolutions.filter((item) => item.instrument).map((item) => item.instrument);
      const marketSession = getNseCashMarketState();
      let quoteSnapshot = {
        status: marketSession.isOpen ? "data_unavailable" : marketSession.status,
        source: "Upstox Full Market Quotes V3",
        receivedAt: new Date().toISOString(), stocks: [],
        feedFreshness: { quoteCount: 0, freshQuoteCount: 0, staleQuoteCount: 0 },
      };
      if (instruments.length && marketSession.isOpen) {
        try { quoteSnapshot = await fetchUpstoxWatchlistQuotes(instruments); }
        catch (error) { quoteSnapshot.error = error instanceof Error ? error.message : "Upstox quote snapshot unavailable."; }
      }
      const bySymbol = new Map((quoteSnapshot.stocks || []).map((item) => [item.symbol, item]));
      const rows = instruments.map((candidate) => {
        const quote = bySymbol.get(candidate.symbol) || {};
        return {
          rank: candidate.rank, symbol: candidate.symbol, series: "EQ", isin: candidate.isin,
          marketCapClass: candidate.marketCapClass, candidateTier: "Research only",
          rankerAgreement: "Upstox intraday ensemble", consensusScore: candidate.rankScore,
          riskAdjustedResearchScore: candidate.rankScore,
          scoreType: "Ensemble percentile rank; not a probability or confidence estimate",
          entryStatus: "disabled", riskFlags: ["Rank-only research candidate", "No paper-trade admission"],
          quoteAvailable: Number.isFinite(Number(quote.ltp)) && Number(quote.ltp) > 0,
          ltp: quote.ltp ?? null, changePct: quote.changePct ?? null,
          high: quote.high ?? null, low: quote.low ?? null, volume: quote.volume ?? null,
          sourceTimestamp: quote.sourceTimestamp ?? null,
          receivedAt: quote.receivedAt ?? quoteSnapshot.receivedAt,
          quoteFresh: quote.quoteFresh === true
        };
      });
      const quoteCount = rows.filter((row) => row.quoteAvailable).length;
      json(res, 200, {
        engine: "athena_upstox_research_monitor",
        status: !marketSession.isOpen ? "market_closed" :
          quoteSnapshot.status === "connected" ? "connected" : "stale",
        source: "Upstox Full Market Quotes V3",
        providerStatus: !marketSession.isOpen ? marketSession.status : quoteSnapshot.status,
        providerError: quoteSnapshot.error || null,
        marketSession,
        expectedDelay: "Request-time private Upstox quote snapshot during the NSE cash session",
        candidateSource: "Private Upstox intraday ensemble",
        candidateCount: ranked.length,
        eligibleCandidateCount: instruments.length,
        excludedCandidates: resolutions.filter((item) => !item.instrument).map((item) => ({
          rank: item.candidate.rank, symbol: item.candidate.symbol, reason: item.error,
        })),
        quotesReceived: quoteCount, rows,
        forecastDate: report.forecastDate, discoveryAsOf: report.forecastDate,
        targetSession: null, forecastPublishedAt: report.updatedAt,
        modelStatus: report.status, tradeFilterStatus: "fail_closed",
        paperTradeCandidateCount: 0,
        feedFreshness: { ...(quoteSnapshot.feedFreshness || {}), quoteCount,
          receivedAt: quoteSnapshot.receivedAt || new Date().toISOString() },
        limitations: [
          "The five rows are private Upstox intraday research ranks, not calibrated predictions.",
          "Quote snapshots are informational; missing or stale quotes remain blank.",
          "No probabilities, predicted returns, paper-trade admissions or orders are produced.",
          "Market data is for the account holder's private use and is not redistributed."
        ]
      });
    } catch (error) {
      json(res, 503, { engine: "athena_upstox_research_monitor", status: "data_unavailable",
        source: "Upstox private research", providerStatus: "upstox_research_error",
        candidateCount: 0, quotesReceived: 0, rows: [], paperTradeCandidateCount: 0,
        error: error instanceof Error ? error.message : "Private Upstox research monitor failed." });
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
        source: "Upstox-synced point-in-time Small/Mid-cap universe",
        count: 0,
        instruments: [],
        error: error instanceof Error ? error.message : "Upstox instrument search unavailable.",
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
          const instrument = await findVerifiedUpstoxCandidate(item.symbol);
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

  if (req.method === "GET" && url.pathname === "/api/upstox/watchlist-snapshot") {
    try {
      const items = await listWatchlistItems();
      const resolutions = await Promise.all(items.map(async item => {
        if (String(item.series || "EQ").toUpperCase() !== "EQ") {
          return { item, instrument: null, error: "Only current NSE cash-equity EQ instruments are quote-eligible." };
        }
        try {
          const instrument = await findVerifiedUpstoxCandidate(item.symbol);
          return { item, instrument: { ...instrument, name: item.name || item.symbol }, error: null };
        } catch (error) {
          return { item, instrument: null,
            error: error instanceof Error ? error.message : "Saved instrument failed current Upstox cohort validation." };
        }
      }));
      const valid = resolutions.filter(item => item.instrument).map(item => item.instrument);
      const marketSession = getNseCashMarketState();
      let snapshot = {
        status: marketSession.isOpen ? (valid.length ? "data_unavailable" : "cohort_unavailable") : marketSession.status,
        source: "Upstox Full Market Quotes V3",
        receivedAt: new Date().toISOString(), stocks: [],
        feedFreshness: { quoteCount: 0, freshQuoteCount: 0, staleQuoteCount: 0 },
      };
      if (marketSession.isOpen && valid.length) {
        try { snapshot = await fetchUpstoxWatchlistQuotes(valid); }
        catch (error) {
          snapshot.error = error instanceof Error ? error.message : "Upstox quote snapshot unavailable.";
        }
      }
      const quoteBySymbol = new Map((snapshot.stocks || []).map(row => [row.symbol, row]));
      const stocks = resolutions.map(({ item, instrument, error }) => {
        const quote = quoteBySymbol.get(item.symbol) || {};
        return {
          ...quote,
          symbol: item.symbol,
          name: item.name || item.symbol,
          series: item.series || "EQ",
          quoteEligible: Boolean(instrument),
          eligibilityReason: error,
          ltp: quote.ltp ?? null,
          quoteFresh: quote.quoteFresh === true,
          status: !instrument ? "not_in_supported_cohort" :
            !marketSession.isOpen ? "market_closed" :
            quote.ltp == null ? "quote_unavailable" :
            quote.quoteFresh ? "fresh" : "stale_or_incomplete",
        };
      });
      const quotesReceived = stocks.filter(row => Number.isFinite(Number(row.ltp)) && Number(row.ltp) > 0).length;
      const gainers = stocks.filter(row => Number(row.changePct) > 0).sort((a,b) => Number(b.changePct) - Number(a.changePct));
      const losers = stocks.filter(row => Number(row.changePct) < 0).sort((a,b) => Number(a.changePct) - Number(b.changePct));
      json(res, 200, {
        ...snapshot, stocks, quotes: stocks, quotesReceived,
        candidateCount: items.length, savedInstrumentCount: items.length,
        eligibleCandidateCount: valid.length, capturedAt: snapshot.receivedAt,
        marketSession,
        source: "Upstox Full Market Quotes V3", feedMode: "private_account_snapshot",
        universe: { coverage: valid.length && quotesReceived === valid.length ? "watchlist_complete" : "watchlist_partial",
          retrievedUniqueCount: quotesReceived, expectedCount: items.length, eligibleCount: valid.length,
          coveragePct: items.length ? Number((quotesReceived / items.length * 100).toFixed(1)) : 0 },
        indices: [], movers: { gainers, losers },
        resolutionFailures: resolutions.filter(item => !item.instrument).map(item => ({
          symbol: item.item.symbol, series: item.item.series, reason: item.error,
        })),
        limitations: [
          "This is a private snapshot of saved Watchlist instruments only, not the full exchange universe.",
          "Upstox quote freshness and last-trade freshness are checked independently.",
          "A quote snapshot is not a guaranteed fill and does not grant paper-trade eligibility.",
          "Market data must remain private to the account holder and must not be redistributed.",
        ],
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
        try { return { ...await findVerifiedUpstoxCandidate(item.symbol), name: item.name || item.symbol }; }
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
