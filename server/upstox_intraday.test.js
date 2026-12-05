import test from "node:test";
import assert from "node:assert/strict";
import { gzipSync } from "node:zlib";
import {
  fetchUpstoxDailyCandles,
  fetchUpstoxIntradayCandles,
  resolveUpstoxNseEquity,
  searchUpstoxNseEquities,
} from "./upstox_intraday.js";

const rows = [
  { segment:"NSE_EQ", exchange:"NSE", isin:"INE002A01018", instrument_type:"EQ", instrument_key:"NSE_EQ|INE002A01018", trading_symbol:"RELIANCE", name:"RELIANCE INDUSTRIES LTD", short_name:"Reliance Industries" },
  { segment:"NSE_EQ", exchange:"NSE", isin:"INE839G01010", instrument_type:"EQ", instrument_key:"NSE_EQ|INE839G01010", trading_symbol:"JOCIL", name:"JOCIL LIMITED" },
  { segment:"NSE_EQ", exchange:"NSE", isin:"INE839G01010", instrument_type:"BE", instrument_key:"NSE_EQ|INE839G01010", trading_symbol:"JOCIL", name:"JOCIL LIMITED" },
  { segment:"NSE_FO", exchange:"NSE", isin:"INE002A01018", instrument_type:"FUT", instrument_key:"NSE_FO|123", trading_symbol:"RELIANCE FUT" },
];
const instrumentFile = gzipSync(Buffer.from(JSON.stringify(rows)));
function response(data, status = 200) {
  return { ok: status >= 200 && status < 300, status, async arrayBuffer(){return data.buffer.slice(data.byteOffset,data.byteOffset+data.byteLength);}, async json(){return data;} };
}
function candleReply(candles) {
  return { ok:true, async json(){ return {status:"success",data:{candles}}; } };
}
const now = new Date("2026-12-07T04:00:00.000Z");

test("search resolves NSE EQ shares and filters out derivatives", async () => {
  const results = await searchUpstoxNseEquities("RELI", {
    fetchImpl: async (url) => {
      assert.match(String(url), /assets\.upstox\.com/);
      return response(instrumentFile);
    },
    now,
    forceRefresh:true,
  });
  assert.equal(results.length,1);
  assert.equal(results[0].symbol,"RELIANCE");
  assert.equal(results[0].series,"EQ");
  assert.equal(results[0].instrumentKey,"NSE_EQ|INE002A01018");
});

test("search supports explicit NSE series and exact symbol resolution", async () => {
  const fetchImpl = async () => response(instrumentFile);
  const be = await searchUpstoxNseEquities("JOCIL", {series:"BE",fetchImpl,now,forceRefresh:true});
  assert.equal(be[0].series,"BE");
  const resolved = await resolveUpstoxNseEquity("RELIANCE",{series:"EQ",fetchImpl,now});
  assert.equal(resolved.instrumentKey,"NSE_EQ|INE002A01018");
  await assert.rejects(resolveUpstoxNseEquity("RELIANCE",{series:"BE",fetchImpl,now}),/No unique active/);
});

test("search rejects short or malformed queries", async () => {
  await assert.rejects(searchUpstoxNseEquities("R"),/at least two/i);
  await assert.rejects(searchUpstoxNseEquities("RELIANCE%"),/at least two/i);
});

test("intraday V3 requests the selected interval with the Analytics Token and normalizes ascending bars", async () => {
  const calls=[];
  const candles=[
    ["2026-12-07T09:17:00+05:30",101,103,100,102,1200,0],
    ["2026-12-07T09:16:00+05:30",100,102,99,101,900,0],
  ];
  const result=await fetchUpstoxIntradayCandles({
    token:"analytics-secret",
    instrumentKey:"NSE_EQ|INE002A01018",
    interval:1,
    now,
    fetchImpl:async(url,options)=>{calls.push({url:String(url),options});return candleReply(candles);}
  });
  assert.equal(calls.length,1);
  assert.match(calls[0].url,/historical-candle\/intraday\/NSE_EQ%7CINE002A01018\/minutes\/1/);
  assert.equal(calls[0].options.headers.Authorization,"Bearer analytics-secret");
  assert.equal(result.candleCount,2);
  assert.equal(result.candles[0].close,101);
  assert.equal(result.candles[1].close,102);
  assert.equal(result.candles[0].date,"09:16");
  assert.equal(result.timeframe,"1m");
  assert.equal(result.candles[0].complete,true);
  assert.equal(result.candles[1].complete,null);
  assert.equal(result.candles[1].barStatus,"potentially_in_progress");
});

test("intraday request fails closed for missing token, unverified instrument key and unsupported interval", async () => {
  let calls=0;
  const fetchImpl=async()=>{calls++;throw new Error("network should not be called");};
  await assert.rejects(fetchUpstoxIntradayCandles({token:"",instrumentKey:"NSE_EQ|INE002A01018",fetchImpl}),/ANALYTICS_TOKEN/);
  await assert.rejects(fetchUpstoxIntradayCandles({token:"x",instrumentKey:"NSE_FO|123",fetchImpl}),/verified NSE equity/);
  await assert.rejects(fetchUpstoxIntradayCandles({token:"x",instrumentKey:"NSE_EQ|INE002A01018",interval:45,fetchImpl}),/Unsupported intraday interval/);
  assert.equal(calls,0);
});

test("intraday request rejects invalid OHLC rows and empty sessions", async () => {
  await assert.rejects(fetchUpstoxIntradayCandles({
    token:"x",instrumentKey:"NSE_EQ|INE002A01018",now,
    fetchImpl:async()=>candleReply([["2026-12-07T09:17:00+05:30",100,99,98,101,100,0]])
  }),/no valid/);
  await assert.rejects(fetchUpstoxIntradayCandles({
    token:"x",instrumentKey:"NSE_EQ|INE002A01018",now,
    fetchImpl:async()=>candleReply([])
  }),/no valid/);
});

test("daily V3 uses the verified instrument key and returns daily candles", async () => {
  const calls=[];
  const result=await fetchUpstoxDailyCandles({
    token:"x",instrumentKey:"NSE_EQ|INE002A01018",now,
    fetchImpl:async(url,options)=>{calls.push({url:String(url),options});return candleReply([["2026-12-04T00:00:00+05:30",100,105,99,104,900,0]]);}
  });
  assert.match(calls[0].url,/historical-candle\/NSE_EQ%7CINE002A01018\/days\/1/);
  assert.equal(result.timeframe,"1D");
  assert.equal(result.candles[0].date,"2026-12-04");
});
