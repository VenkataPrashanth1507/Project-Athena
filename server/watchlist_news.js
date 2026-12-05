function decodeXml(value) {
  return String(value || "")
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'");
}
function tag(block, name) {
  const match = block.match(new RegExp("<" + name + "(?:\\s[^>]*)?>([\\s\\S]*?)<\\/" + name + ">","i"));
  return match ? decodeXml(match[1]).trim() : "";
}
function indiaSessionStart(sessionDate) {
  return Date.parse(sessionDate + "T00:00:00+05:30");
}
function indiaSessionEnd(sessionDate) {
  // Exclude post-close headlines from possible explanations of that session's price move.
  return Date.parse(sessionDate + "T15:45:00+05:30");
}
export function parseGoogleNewsRss(xml, { sessionDate, limit = 5 } = {}) {
  const raw = String(xml || "");
  if (raw.length > 2_000_000) throw new RangeError("News feed response exceeds the 2 MB safety limit.");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(sessionDate || ""))) throw new TypeError("A YYYY-MM-DD session date is required.");
  const from = indiaSessionStart(sessionDate);
  const to = indiaSessionEnd(sessionDate);
  const items = [];
  const matcher = /<item\b[^>]*>([\s\S]*?)<\/item>/gi;
  let match;
  while ((match = matcher.exec(raw)) !== null) {
    const block = match[1];
    const title = tag(block, "title");
    const link = tag(block, "link");
    const pubDate = tag(block, "pubDate");
    const publishedAtMs = Date.parse(pubDate);
    if (!title || !/^https?:\/\//i.test(link) || !Number.isFinite(publishedAtMs) ||
        publishedAtMs < from || publishedAtMs > to) continue;
    items.push({
      title: title.slice(0, 300),
      url: link,
      source: tag(block, "source").slice(0, 100) || null,
      publishedAt: new Date(publishedAtMs).toISOString(),
      publishedAtRaw: pubDate,
    });
  }
  items.sort((a, b) => Date.parse(b.publishedAt) - Date.parse(a.publishedAt));
  const unique = [...new Map(items.map((item) => [item.url, item])).values()];
  return unique.slice(0, Math.max(1, Math.min(10, Number(limit) || 5)));
}
export async function fetchCompanyNewsForSession({
  symbol,
  companyName,
  sessionDate,
  fetchImpl = globalThis.fetch,
} = {}) {
  const ticker = String(symbol || "").trim().toUpperCase();
  const name = String(companyName || ticker).trim().slice(0, 120);
  if (!/^[A-Z0-9&.-]{1,30}$/.test(ticker)) throw new TypeError("A valid NSE symbol is required.");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(sessionDate || ""))) throw new TypeError("A valid session date is required.");
  if (typeof fetchImpl !== "function") throw new TypeError("A fetch implementation is required.");
  const query = '"' + name.replace(/["<>]/g, " ") + '" ' + ticker + " NSE stock when:5d";
  const url = new URL("https://news.google.com/rss/search");
  url.searchParams.set("q", query);
  url.searchParams.set("hl", "en-IN");
  url.searchParams.set("gl", "IN");
  url.searchParams.set("ceid", "IN:en");
  try {
    const response = await fetchImpl(url.toString(), {
      method: "GET",
      headers: { Accept: "application/rss+xml, application/xml, text/xml" },
      signal: AbortSignal.timeout(7000),
    });
    if (!response.ok) throw new Error("News search returned HTTP " + response.status + ".");
    const xml = await response.text();
    const items = parseGoogleNewsRss(xml, { sessionDate, limit: 5 });
    return {
      status: items.length ? "available" : "no_matching_headlines",
      provider: "Google News RSS",
      query,
      items,
      note: "Headlines are search matches, not verified corporate disclosures or proof of the price move's cause.",
    };
  } catch (error) {
    return {
      status: "unavailable",
      provider: "Google News RSS",
      query,
      items: [],
      error: error instanceof Error ? error.message : "News search failed.",
      note: "No news-based attribution is available; do not infer a catalyst from technical data alone.",
    };
  }
}
