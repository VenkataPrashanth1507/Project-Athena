/**
 * Official NSE Bhavcopy MCP adapter for daily OHLCV history.
 * This is end-of-day data, not intraday candles or a live quote feed.
 */
function parseMcpJson(result) {
  if (result?.isError) throw new Error("NSE Bhavcopy MCP returned a tool error");
  if (result?.structuredContent && typeof result.structuredContent === "object") {
    return result.structuredContent;
  }
  const textBlock = Array.isArray(result?.content)
    ? result.content.find((item) => item?.type === "text" && typeof item.text === "string")
    : null;
  if (!textBlock) throw new Error("NSE Bhavcopy MCP returned no structured or text content");
  try {
    return JSON.parse(textBlock.text);
  } catch {
    throw new Error("NSE Bhavcopy MCP returned non-JSON history content");
  }
}

function extractRows(payload) {
  if (Array.isArray(payload)) return payload;
  if (!payload || typeof payload !== "object") return [];
  for (const key of ["data", "rows", "history", "records", "candles", "result"]) {
    const value = payload[key];
    if (Array.isArray(value)) return value;
    if (value && typeof value === "object") {
      const nested = extractRows(value);
      if (nested.length) return nested;
    }
  }
  return [];
}

function numeric(value) {
  if (value === null || value === undefined || value === "") return null;
  const result = Number(String(value).replace(/,/g, "").trim());
  return Number.isFinite(result) ? result : null;
}

function isoDate(value) {
  if (value === null || value === undefined || value === "") return null;
  const text = String(value).trim();
  const iso = /^(\d{4})-(\d{2})-(\d{2})/.exec(text);
  if (iso) return text.slice(0, 10);
  const dmy = /^(\d{2})[-/](\d{2})[-/](\d{4})$/.exec(text);
  if (dmy) return dmy[3] + "-" + dmy[2] + "-" + dmy[1];
  const parsed = Date.parse(text);
  return Number.isFinite(parsed) ? new Date(parsed).toISOString().slice(0, 10) : null;
}

function field(row, ...names) {
  for (const name of names) {
    if (row?.[name] !== undefined && row?.[name] !== null) return row[name];
    const match = Object.keys(row || {}).find((key) => key.toLowerCase() === name.toLowerCase());
    if (match) return row[match];
  }
  return null;
}

export function normaliseNseDailyHistory(result, { symbol } = {}) {
  const payload = parseMcpJson(result);
  if (payload?.error) throw new Error(String(payload.error));
  if (payload?.status === "error" || payload?.status === "failed") {
    throw new Error(String(payload.message || "NSE Bhavcopy history request failed"));
  }
  const rows = extractRows(payload);
  const candles = rows.map((row) => {
    const date = isoDate(field(row, "date", "tradeDate", "tradingDate", "timestamp", "time"));
    const open = numeric(field(row, "open", "openPrice"));
    const high = numeric(field(row, "high", "highPrice"));
    const low = numeric(field(row, "low", "lowPrice"));
    const close = numeric(field(row, "close", "closePrice", "last"));
    const volume = numeric(field(row, "volume", "tradedQty", "totalTradedQuantity", "quantity"));
    if (!date || [open, high, low, close, volume].some((value) => value === null)) return null;
    if (open <= 0 || high <= 0 || low <= 0 || close <= 0 || volume < 0 ||
        high < Math.max(open, close, low) || low > Math.min(open, close, high)) return null;
    return {
      date,
      timestamp: new Date(date + "T12:00:00+05:30").toISOString(),
      open, high, low, close, volume,
      interval: "1D",
      complete: true,
    };
  }).filter(Boolean).sort((a, b) => a.date.localeCompare(b.date));

  const unique = [];
  const seen = new Set();
  for (const candle of candles) {
    if (seen.has(candle.date)) continue;
    seen.add(candle.date);
    unique.push(candle);
  }
  if (!unique.length) {
    throw new Error("NSE Bhavcopy returned no valid daily OHLCV rows for " + String(symbol || "the requested symbol"));
  }
  return unique;
}

/**
 * Uses NSE's public Bhavcopy MCP server. NSE documents daily OHLCV history,
 * up to three months per call, updated after each trading day. No broker
 * account or API key is used.
 */
export async function fetchNseDailyHistory(symbol, {
  client,
  now = new Date(),
} = {}) {
  const normalizedSymbol = String(symbol || "").trim().toUpperCase();
  if (!/^[A-Z0-9&.-]{1,30}$/.test(normalizedSymbol)) {
    throw new TypeError("A valid NSE symbol is required");
  }
  if (!client || typeof client.callTool !== "function") {
    throw new TypeError("An NSE Bhavcopy MCP client is required");
  }
  const result = await client.callTool({
    name: "get_stock_history",
    arguments: { symbol: normalizedSymbol },
  });
  const candles = normaliseNseDailyHistory(result, { symbol: normalizedSymbol });
  return {
    status: "connected",
    source: "NSE Bhavcopy MCP",
    symbol: normalizedSymbol,
    timeframe: "1D",
    dataMode: "official_end_of_day_bhavcopy",
    receivedAt: now.toISOString(),
    sourceTimestamp: candles[candles.length - 1].date,
    candleCount: candles.length,
    candles,
    limitations: [
      "These are daily end-of-day OHLCV candles, not intraday or five-minute bars.",
      "NSE states Bhavcopy data is updated after market close; the newest row is the latest published trading session.",
      "NSE MCP data is for informational/educational use and must not be used to train or fine-tune AI models or algorithms.",
      "Daily prices are raw as published; corporate actions must be reviewed before long-range return comparisons.",
    ],
  };
}
