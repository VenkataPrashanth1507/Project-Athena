/**
 * Optional Upstox V3 request-time quote snapshot for verified NSE EQ candidates.
 * Uses the same server-only analytics/access token as the intraday candle adapter.
 * No provider values are written to the browser until response validation succeeds.
 */
function isoTimestamp(value) {
  if (value === null || value === undefined || value === "") return null;
  const date = typeof value === "number" || /^\d+$/.test(String(value))
    ? new Date(Number(value))
    : new Date(value);
  return Number.isFinite(date.getTime()) ? date.toISOString() : null;
}

function numberOrNull(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function unavailable(reason, extras = {}) {
  return {
    status: "data_unavailable",
    source: "Upstox Market Quote V3",
    dataMode: "request_time_exchange_snapshot",
    receivedAt: new Date().toISOString(),
    stocks: [],
    unavailableReason: reason,
    feedFreshness: { quoteCount: 0, quoteSourceTimestampCount: 0 },
    limitations: [
      "Quotes are request-time snapshots, not a persistent WebSocket stream.",
      "Only verified Small-/Mid-cap main-board EQ candidates are requested.",
      "Missing fields and provider failures are not filled or inferred.",
    ],
    ...extras,
  };
}

export async function fetchUpstoxWatchlistQuotes(candidates, {
  env = process.env,
  fetchImpl = globalThis.fetch,
  now = new Date(),
} = {}) {
  if (!Array.isArray(candidates)) throw new TypeError("A verified candidate array is required");
  const token = String(env.UPSTOX_ACCESS_TOKEN || "").trim();
  if (!token) {
    return unavailable("Upstox is selected for quotes, but UPSTOX_ACCESS_TOKEN is not configured in the Render service environment.", {
      providerStatus: "credentials_missing",
      configurationRequired: ["ATHENA_QUOTE_PROVIDER=upstox_v3", "UPSTOX_ACCESS_TOKEN"],
    });
  }
  if (typeof fetchImpl !== "function") {
    return unavailable("The server runtime does not provide an HTTP client.", { providerStatus: "http_client_unavailable" });
  }

  const unique = [...new Map(candidates.map((candidate) => [
    String(candidate?.symbol || "").trim().toUpperCase(),
    candidate,
  ])).values()];
  const eligible = unique.filter((candidate) =>
    /^[A-Z0-9&.-]{1,30}$/.test(String(candidate?.symbol || "").toUpperCase()) &&
    String(candidate?.series || "").toUpperCase() === "EQ" &&
    /^INE[A-Z0-9]{9}$/.test(String(candidate?.isin || "").toUpperCase())
  );
  if (eligible.length !== unique.length) {
    return unavailable("At least one watchlist candidate failed the symbol, EQ-series or ISIN validation.", {
      providerStatus: "candidate_validation_failed",
    });
  }
  if (!eligible.length) {
    return unavailable("No verified EQ candidates were supplied.", { providerStatus: "empty_watchlist" });
  }

  const instrumentKeys = eligible.map((candidate) => "NSE_EQ|" + String(candidate.isin).toUpperCase());
  const url = new URL("https://api.upstox.com/v3/market-quote/quotes");
  url.searchParams.set("instrument_key", instrumentKeys.join(","));
  let response;
  try {
    response = await fetchImpl(url.toString(), {
      method: "GET",
      headers: { Accept: "application/json", Authorization: "Bearer " + token },
      signal: typeof AbortSignal !== "undefined" && AbortSignal.timeout ? AbortSignal.timeout(10_000) : undefined,
    });
  } catch (error) {
    return unavailable(error instanceof Error ? error.message : "Upstox quote request failed.", {
      providerStatus: "request_failed",
    });
  }
  if (!response?.ok) {
    return unavailable("Upstox Market Quote V3 returned HTTP " + String(response?.status ?? "unknown") + ".", {
      providerStatus: "http_error",
    });
  }

  let payload;
  try { payload = await response.json(); }
  catch { return unavailable("Upstox returned a non-JSON quote response.", { providerStatus: "invalid_json" }); }

  if (payload?.status && payload.status !== "success") {
    return unavailable("Upstox returned a non-success response status.", { providerStatus: "provider_error" });
  }
  const data = payload?.data;
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    return unavailable("Upstox quote response did not contain a keyed data object.", { providerStatus: "invalid_schema" });
  }

  const responseTimestamp = isoTimestamp(payload.timestamp || payload.data?.timestamp) || now.toISOString();
  const stocks = [];
  const missingSymbols = [];
  for (const candidate of eligible) {
    const symbol = String(candidate.symbol).trim().toUpperCase();
    const instrumentKey = "NSE_EQ|" + String(candidate.isin).toUpperCase();
    let quote = data["NSE_EQ:" + symbol];
    if (!quote || typeof quote !== "object") {
      quote = Object.values(data).find((row) =>
        row && typeof row === "object" &&
        String(row.symbol || "").toUpperCase() === symbol &&
        String(row.instrument_token || "").toUpperCase() === instrumentKey
      );
    }
    if (!quote || String(quote.symbol || "").toUpperCase() !== symbol ||
        (quote.instrument_token && String(quote.instrument_token).toUpperCase() !== instrumentKey)) {
      missingSymbols.push(symbol);
      continue;
    }

    const ltp = numberOrNull(quote.last_price);
    const ohlc = quote.ohlc && typeof quote.ohlc === "object" ? quote.ohlc : {};
    const previousClose = numberOrNull(quote.prev_close_price ?? ohlc.close);
    if (ltp === null || ltp <= 0) {
      missingSymbols.push(symbol);
      continue;
    }
    const change = numberOrNull(quote.net_change);
    const changePct = previousClose !== null && previousClose > 0
      ? Number((((ltp - previousClose) / previousClose) * 100).toFixed(6))
      : null;
    stocks.push({
      symbol,
      series: "EQ",
      ltp,
      open: numberOrNull(ohlc.open),
      high: numberOrNull(ohlc.high),
      low: numberOrNull(ohlc.low),
      previousClose,
      change,
      changePct,
      volume: numberOrNull(quote.volume ?? ohlc.volume),
      sourceTimestamp: isoTimestamp(quote.timestamp || quote.last_trade_time) || responseTimestamp,
      receivedAt: now.toISOString(),
      providerInstrumentKey: instrumentKey,
    });
  }

  const timestampCount = stocks.filter((stock) => Boolean(stock.sourceTimestamp)).length;
  return {
    status: stocks.length ? "connected" : "data_unavailable",
    source: "Upstox Market Quote V3",
    dataMode: "request_time_exchange_snapshot",
    expectedDelay: "Upstox describes these as exchange snapshots returned at request time; source timestamps are retained per symbol.",
    receivedAt: now.toISOString(),
    stocks,
    unavailableReason: stocks.length ? null : "Upstox returned no validated positive-LTP quotes for the requested candidates.",
    providerStatus: stocks.length ? "connected" : "no_valid_quotes",
    missingSymbols,
    feedFreshness: {
      responseTimestamp,
      quoteCount: stocks.length,
      quoteSourceTimestampCount: timestampCount,
    },
    limitations: [
      "Quotes are request-time exchange snapshots; use the Upstox WebSocket feed for continuous tick updates.",
      "Only the supplied verified Small-/Mid-cap main-board EQ watchlist was requested.",
      "No missing source field is inferred, and no live prediction or order instruction is generated.",
    ],
  };
}
