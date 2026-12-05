import test from "node:test";
import assert from "node:assert/strict";
import { fetchCompanyNewsForSession, parseGoogleNewsRss } from "./watchlist_news.js";

test("parses matching-session Google News RSS headlines with source and timestamp", () => {
  const xml = `<?xml version="1.0"?><rss><channel>
    <item><title>Company reports strong quarterly growth</title><link>https://news.example/story-1</link><pubDate>Thu, 03 Dec 2026 12:30:00 +0530</pubDate><source>Example News</source></item>
    <item><title>Old article</title><link>https://news.example/story-2</link><pubDate>Mon, 01 Dec 2026 10:00:00 +0530</pubDate></item>
    <item><title>After-session report</title><link>https://news.example/story-3</link><pubDate>Sat, 05 Dec 2026 10:00:00 +0530</pubDate></item>
    <item><title>Company results &amp; outlook</title><link>https://news.example/story-4</link><pubDate>Fri, 04 Dec 2026 15:00:00 +0530</pubDate></item>
    <item><title>After-close headline</title><link>https://news.example/story-5</link><pubDate>Fri, 04 Dec 2026 17:00:00 +0530</pubDate></item>
  </channel></rss>`;
  const items = parseGoogleNewsRss(xml,{sessionDate:"2026-12-04"});
  assert.equal(items.length,1);
  assert.match(items[0].title,/results & outlook/);
  assert.equal(items[0].source,null);
  assert.equal(items[0].publishedAtRaw,"Fri, 04 Dec 2026 15:00:00 +0530");
});

test("company news fetch is bounded and preserves a failure as unavailable", async () => {
  const result = await fetchCompanyNewsForSession({
    symbol:"TEST",companyName:"Test Limited",sessionDate:"2026-12-04",
    fetchImpl:async(url,options)=>{
      assert.ok(String(url).includes("news.google.com/rss/search"));
      assert.equal(options.method,"GET");
      return {ok:false,status:503};
    }
  });
  assert.equal(result.status,"unavailable");
  assert.deepEqual(result.items,[]);
  assert.match(result.note,/do not infer/i);
});
