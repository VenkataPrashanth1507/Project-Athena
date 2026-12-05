import test from "node:test";
import assert from "node:assert/strict";
import { fetchUpstoxWatchlistSnapshot } from "./upstox_market_data.js";

function quoteReply(payload) {
  return {ok:true,status:200,async json(){return payload;}};
}
test("private Watchlist quotes accept explicitly saved EQ instruments without AMFI Radar classification",async()=>{
  const now=new Date("2026-12-07T04:30:00.000Z");
  const instrument={symbol:"TEST",series:"EQ",isin:"INE123456789",instrumentKey:"NSE_EQ|INE123456789"};
  const calls=[];
  const result=await fetchUpstoxWatchlistSnapshot({
    token:"analytics-token",
    instruments:[instrument],
    now,
    fetchImpl:async(url,options)=>{
      calls.push({url:String(url),options});
      return quoteReply({status:"success",data:{"NSE_EQ:TEST":{
        instrument_token:"NSE_EQ|INE123456789",symbol:"TEST",
        last_price:120,net_change:5,volume:2500,
        ohlc:{open:117,high:121,low:116,close:115},
        timestamp:now.toISOString(),last_trade_time:now.toISOString(),
        depth:{buy:[{price:119,quantity:20}],sell:[{price:121,quantity:15}]}
      }}});
    }
  });
  assert.equal(calls.length,1);
  assert.ok(calls[0].url.includes("/v2/market-quote/quotes"));
  assert.equal(calls[0].options.headers.Authorization,"Bearer analytics-token");
  assert.equal(result.status,"connected");
  assert.equal(result.quoteCount,1);
  assert.equal(result.quotes[0].last,120);
  assert.equal(result.quotes[0].previousClose,115);
  assert.equal(result.quotes[0].marketCapClass,"Private Watchlist");
});

test("private Watchlist quote adapter fails closed for missing token and invalid keys",async()=>{
  let calls=0;
  const fetchImpl=async()=>{calls++;throw new Error("unexpected network call");};
  await assert.rejects(fetchUpstoxWatchlistSnapshot({token:"",instruments:[],fetchImpl}),/ANALYTICS_TOKEN/);
  const result=await fetchUpstoxWatchlistSnapshot({token:"x",instruments:[{symbol:"TEST",series:"EQ",isin:"bad",instrumentKey:"NSE_EQ|bad"}],fetchImpl});
  assert.equal(result.status,"data_unavailable");
  assert.equal(calls,0);
});
