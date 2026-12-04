/**
 * NSE CM Market ingestion for Athena.
 * Uses prefix-partitioned stock retrieval because the provider caps each
 * equity request at 500 rows. Coverage is explicitly checked against status.
 */
const PREFIXES = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789".split("");
const PAGE_LIMIT = 500;
const CONCURRENCY = 4;

export function parseMcpPayload(result) {
  if (result?.isError) throw new Error("NSE CM Market MCP returned a tool error");
  if (result?.structuredContent && typeof result.structuredContent === "object") {
    if (result.structuredContent.error) throw new Error(String(result.structuredContent.error));
    return result.structuredContent;
  }
  const blocks = (result?.content || []).filter((x) => x?.type === "text").map((x) => x.text);
  if (!blocks.length) throw new Error("NSE CM Market MCP returned no text payload");
  let parsed;
  try { parsed = JSON.parse(blocks.join("\n")); }
  catch { throw new Error("NSE CM Market MCP returned invalid JSON"); }
  if (parsed?.error) throw new Error(String(parsed.error));
  return parsed;
}

async function call(client, name, args = {}) {
  return parseMcpPayload(await client.callTool({ name, arguments: args }));
}

async function callOptional(client, name, args = {}) {
  try {
    return { data: await call(client, name, args), error: null };
  } catch (error) {
    return {
      data: null,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

async function mapLimit(items, limit, worker) {
  const out = new Array(items.length);
  let cursor = 0;
  async function run() {
    while (true) {
      const index = cursor++;
      if (index >= items.length) return;
      out[index] = await worker(items[index], index);
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, run));
  return out;
}

function normaliseStock(row, receivedAt, prefix) {
  const symbol = String(row?.symbol || "").trim().toUpperCase();
  const series = String(row?.series || "").trim().toUpperCase();
  if (!symbol || !series) return null;
  return {
    symbol, series,
    ltp: numberOrNull(row.lastTradedPrice ?? row.ltp),
    open: numberOrNull(row.openPrice ?? row.open),
    high: numberOrNull(row.highPrice ?? row.high),
    low: numberOrNull(row.lowPrice ?? row.low),
    previousClose: numberOrNull(row.preClosePrice ?? row.prev_price),
    change: numberOrNull(row.change ?? row.net_price),
    changePct: numberOrNull(row.perChange ?? row.changePct),
    volume: numberOrNull(row.volume ?? row.trade_quantity),
    turnoverValue: numberOrNull(row.value ?? row.turnover),
    high52Week: numberOrNull(row.fiftyTwoWeekHigh),
    low52Week: numberOrNull(row.fiftyTwoWeekLow),
    change30dPct: numberOrNull(row.perChange30d),
    sourceTimestamp: row.latestTimestamp || null,
    receivedAt,
    retrievalPrefix: prefix,
  };
}

function numberOrNull(value) {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export async function fetchCmMarketSnapshot(client, now = new Date()) {
  const receivedAt = now.toISOString();

  // Read provider health first. The all-stocks and movers APIs are cache-backed;
  // when their status endpoints say the caches have never populated, do not
  // fan out dozens of requests that cannot return data.
  const [marketStatus, stockStatus] = await Promise.all([
    call(client, "cm_get_data_status"),
    call(client, "cm_get_allstocks_status"),
  ]);

  const indicesResult = await callOptional(client, "cm_get_live_indices", {
    group: "all",
    nameFilter: "",
  });

  const moversUnavailable =
    marketStatus?.indices?.gainers?.available === false &&
    marketStatus?.indices?.loosers?.available === false;
  const moversResult = moversUnavailable
    ? {
        data: null,
        error: "NSE gainers/losers cache unavailable (lastCrawled: " +
          String(marketStatus?.indices?.gainers?.lastCrawled || "unknown") + ").",
      }
    : await callOptional(client, "nse_get_market_movers", {
        indexName: "",
        limit: 50,
      });

  const batches = stockStatus?.available === false
    ? []
    : await mapLimit(PREFIXES, CONCURRENCY, async (prefix) => {
        const response = await call(client, "cm_get_equity_stocks", {
          limit: PAGE_LIMIT,
          symbolFilter: prefix,
        });
        const rows = Array.isArray(response.stocks) ? response.stocks : [];
        return {
          prefix,
          returned: Number.isFinite(Number(response.returned)) ? Number(response.returned) : rows.length,
          updatedAt: response.updatedAt || null,
          truncated: rows.length >= PAGE_LIMIT || Number(response.returned) >= PAGE_LIMIT,
          stocks: rows.map((row) => normaliseStock(row, receivedAt, prefix)).filter(Boolean),
        };
      });

  const byKey = new Map();
  for (const batch of batches) {
    for (const stock of batch.stocks) byKey.set(stock.symbol + ":" + stock.series, stock);
  }
  const stocks = [...byKey.values()].sort((a, b) =>
    a.symbol.localeCompare(b.symbol) || a.series.localeCompare(b.series));
  const expected = numberOrNull(stockStatus?.segmentCounts?.EQUITY);
  const truncatedPrefixes = batches.filter((x) => x.truncated).map((x) => x.prefix);
  const coverage = expected === null ? "unverified" :
    stocks.length >= expected && truncatedPrefixes.length === 0 ? "complete" :
    stocks.length < expected ? "partial" : "ambiguous";

  const indices = indicesResult.data || {};
  const indexGroups = indices?.indices && typeof indices.indices === "object" && !Array.isArray(indices.indices)
    ? indices.indices : null;
  const indexRows = Array.isArray(indices.indices) ? indices.indices :
    indexGroups ? Object.entries(indexGroups).flatMap(([group, rows]) =>
      Array.isArray(rows) ? rows.map((row) => ({ ...row, group })) : []) :
    Array.isArray(indices.data) ? indices.data : [];

  const moverData = moversResult.data?.data && typeof moversResult.data.data === "object"
    ? moversResult.data.data : (moversResult.data || {});
  const gainers = Array.isArray(moverData.gainers) ? moverData.gainers : [];
  const losers = Array.isArray(moverData.losers) ? moverData.losers : [];

  const hasAnyData = stocks.length > 0 || indexRows.length > 0 ||
    gainers.length > 0 || losers.length > 0;
  const status = hasAnyData ? "connected" : "data_unavailable";
  const unavailableReasons = [];
  if (stockStatus?.available === false) {
    unavailableReasons.push(
      "NSE all-stocks cache unavailable (lastCrawled: " +
      String(stockStatus.lastCrawled || "unknown") +
      "); skipped all 36 equity-prefix requests."
    );
  }
  if (indicesResult.error) unavailableReasons.push("Index feed: " + indicesResult.error);
  if (moversResult.error) unavailableReasons.push("Market movers: " + moversResult.error);
  if (!hasAnyData && unavailableReasons.length === 0) {
    unavailableReasons.push("NSE CM Market returned no usable equity, index or market-mover rows.");
  }

  return {
    status,
    providerStatus: status === "connected" ? "connected" :
      stockStatus?.available === false ? "upstream_cache_unavailable" : "upstream_data_unavailable",
    source: "NSE CM Market MCP",
    receivedAt,
    unavailableReason: status === "connected" ? null : unavailableReasons.join(" "),
    feedFreshness: {
      marketMovers: marketStatus,
      allStocks: stockStatus,
      indexError: indicesResult.error,
      moversError: moversResult.error,
      equityBatchTimestamps: Object.fromEntries(batches.map((x) => [x.prefix, x.updatedAt])),
    },
    universe: {
      segment: "EQUITY",
      expectedCount: expected,
      retrievedUniqueCount: stocks.length,
      coverage,
      coveragePct: expected ? Number((stocks.length / expected * 100).toFixed(2)) : null,
      prefixesQueried: batches.map((x) => x.prefix),
      truncatedPrefixes,
      note: coverage === "complete"
        ? "Retrieved count meets the provider's reported EQUITY count with no saturated prefix."
        : stockStatus?.available === false
          ? "Provider all-stocks cache is unavailable; no equity prefixes were queried."
          : "Universe coverage is not proven complete. Treat missing symbols as unknown; do not infer that they are absent from NSE.",
    },
    stocks,
    indices: indexRows,
    movers: { gainers, losers },
    limitations: [
      "Feed snapshots are periodically refreshed; source timestamps are retained per record.",
      "This feed does not provide a complete Level 1/2 order book, executable spread, depth or validated market-impact estimate.",
      "A complete universe scan requires every prefix partition to be retrieved and reconciled against the provider's segment count.",
      "The provider value/turnover field is preserved as turnoverValue; confirm its unit contract before using it in rupee-denominated thresholds.",
      ...(status === "connected" ? [] : ["The upstream NSE cache is unavailable. Athena does not retry empty-cache requests or substitute stale values."]),
    ],
  };
}

export const CM_MARKET_PREFIXES = PREFIXES;


/**
 * Fetch only the already-verified Radar watchlist symbols.
 * This is intentionally separate from fetchCmMarketSnapshot(), which scans
 * the whole equity universe for the CM Market research tab.
 */
export async function fetchCmWatchlistQuotes(client, candidates, now = new Date()) {
  if (!Array.isArray(candidates)) throw new TypeError("A verified candidate array is required");
  const receivedAt = now.toISOString();
  const stockStatus = await call(client, "cm_get_allstocks_status");

  // The quote endpoint is backed by the provider's all-stocks cache. Fail
  // explicitly when that cache has never populated instead of issuing a
  // watchlist worth of requests that can only return the same cache error.
  if (stockStatus?.available === false) {
    return {
      status: "data_unavailable",
      source: "NSE CM Market MCP",
      receivedAt,
      dataMode: "delayed_informational_snapshot",
      feedFreshness: {
        allStocks: stockStatus,
        quoteCount: 0,
        quoteSourceTimestampCount: 0,
      },
      stocks: [],
      unavailableReason: "NSE CM Market upstream all-stocks cache is unavailable (lastCrawled: " +
        String(stockStatus.lastCrawled || "not supplied") + "). The dashboard is polling, but the provider has no cached stock quotes to return.",
      providerStatus: "upstream_cache_unavailable",
      quoteFailures: [],
      limitations: [
        "NSE MCP snapshots are delayed/cached informational values, not tick-by-tick data.",
        "NSE quote data is not converted into OHLCV candles.",
      ],
    };
  }

  const uniqueCandidates = [...new Map(candidates.map((candidate) => [
    String(candidate?.symbol || "").trim().toUpperCase(),
    candidate,
  ])).values()];

  const quoteFailures = [];
  const batches = await mapLimit(uniqueCandidates, CONCURRENCY, async (candidate) => {
    const symbol = String(candidate?.symbol || "").trim().toUpperCase();
    if (!/^[A-Z0-9&.-]{1,30}$/.test(symbol) ||
        String(candidate?.series || "").toUpperCase() !== "EQ") {
      quoteFailures.push({ symbol: symbol || null, reason: "Candidate failed the symbol or EQ-series gate." });
      return null;
    }
    try {
      const response = await call(client, "cm_get_stock_quote", { symbol });
      const raw = response?.data ?? response?.quote ?? response?.stock ?? response;
      const row = Array.isArray(raw) ? raw[0] : raw;
      if (!row || typeof row !== "object" || row.error) {
        quoteFailures.push({ symbol, reason: "Provider returned no usable quote row." });
        return null;
      }
      const returnedSymbol = String(row.symbol || symbol).trim().toUpperCase();
      const returnedSeries = String(row.series || candidate.series).trim().toUpperCase();
      if (returnedSymbol !== symbol || returnedSeries !== "EQ") {
        quoteFailures.push({ symbol, reason: "Provider quote symbol or series did not match the verified candidate." });
        return null;
      }
      return normaliseStock({
        ...row,
        symbol: returnedSymbol,
        series: returnedSeries,
      }, receivedAt, symbol[0]);
    } catch (error) {
      // Preserve a concise failure reason so the UI can distinguish a
      // missing upstream cache from a per-symbol provider or schema failure.
      quoteFailures.push({
        symbol,
        reason: error instanceof Error ? error.message : "Provider quote request failed.",
      });
      return null;
    }
  });

  const stocks = batches.filter(Boolean);
  const pricedStocks = stocks.filter((stock) => Number.isFinite(stock.ltp) && stock.ltp > 0);
  return {
    status: pricedStocks.length ? "connected" : "data_unavailable",
    source: "NSE CM Market MCP",
    receivedAt,
    dataMode: "delayed_informational_snapshot",
    unavailableReason: pricedStocks.length ? null :
      (quoteFailures[0]?.reason || "NSE CM Market returned no valid positive-LTP quotes."),
    providerStatus: pricedStocks.length ? "connected" : "quote_unavailable",
    quoteFailures: quoteFailures.slice(0, 5),
    feedFreshness: {
      allStocks: stockStatus,
      quoteCount: pricedStocks.length,
      quoteSourceTimestampCount: pricedStocks.filter((stock) => Boolean(stock.sourceTimestamp)).length,
    },
    stocks,
    limitations: [
      "Only the supplied verified watchlist symbols are queried; this is not a full-universe scan.",
      "NSE MCP values are delayed/cached informational snapshots, not real-time trading data.",
      "Missing symbols, source timestamps and numeric quote values are not inferred or forward-filled.",
    ],
  };
}
