var D=JSON.parse(document.getElementById("payload").textContent);
D = Object.assign({}, D, {
  summary: Object.assign({}, D.summary, {
    latest: "Upstox rebuild pending", first: "—", sessions: 0,
    buildUtc: "Upstox-only migration · legacy outputs withheld",
    latestSymbols: 0, latestEquitySymbols: 0, adv: 0, dec: 0,
    median: null, turnover: null, g5: 0, l5: 0,
    seriesLatest: {}, seriesAll: {}, assetClassSymbolCounts: {},
    unknownSeries: {}, smeEquityRows: 0, nonEquityLatestSymbols: 0,
    separateSmeFiles: 0, target: 0, rows: 0, symbols: 0,
    rawManifest: 0, partitions: 0, duplicates: 0, badClose: 0,
    dateMismatch: 0, smRows: 0,
    notes: ["Legacy NSE-derived market data is retained only in the repository for audit. It is not displayed or used for active research. The Upstox-only corpus and point-in-time universe must pass validation before this view is repopulated."]
  }),
  assistantSuggestions: {status:"data_unavailable",candidates:[],researchCandidates:[],note:"Waiting for a validated Upstox-only discovery cohort."},
  suggestions: [],
  marketCap: {status:"unavailable",asOf:"Awaiting Upstox-only point-in-time universe rebuild"},
  analysis: {
    asOf:"Upstox-only rebuild pending",
    regime:"DATA UNAVAILABLE",
    rationale:"Legacy NSE-derived analytics are withheld during the provider migration.",
    breadth:{advancers:0,decliners:0,positive5dPct:null,positive20dPct:null,dailyIqrPct:null},
    activity:{volumeExpanding:0,volumeConfirmedBreakouts:0},
    risk:{thinLiquidityPct:null,thinLiquidityCount:0,rowsWithLiquidityHistory:0,activeEquities:0},
    observations:[],momentumWatch:[],breakoutWatch:[]
  },
  daily: [], liquidity: {}, gainers: [], radar: [],
  volume: [], turnoverLeaders: [], backtest: []
});
var S=D.summary;
var providerBanner=document.createElement("div");
providerBanner.className="notice";
providerBanner.textContent="UPSTOX PRIVATE RESEARCH: legacy NSE-derived Radar, suggestions, market breadth and backtest outputs are withheld. Active market data now comes only from the private Upstox corpus. The private Upstox five-name rank-only research list appears in Model Performance and the Upstox Market Monitor. Probabilities, predicted returns and paper-trade admissions stay disabled.";
var dashboardMain=document.querySelector("main");
if(dashboardMain)dashboardMain.insertBefore(providerBanner,dashboardMain.firstChild);
function f(v,d){if(v===null||v===undefined||!isFinite(v))return "—";return Number(v).toLocaleString("en-IN",{maximumFractionDigits:d===undefined?2:d})}
function money(v){return v===null?"—":"₹"+f(v)+" Cr"}
function pc(v){return v===null?"—":(v>0?"+":"")+f(v)+"%"}
function cls(v){return v>0?"pos":v<0?"neg":""}
function h(s){return String(s===null||s===undefined?"":s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
document.getElementById("datetag").textContent="Latest session · "+S.latest;
document.getElementById("daterange").textContent=S.first+" to "+S.latest+" · "+f(S.sessions,0)+" verified sessions";
document.getElementById("radardate").textContent=S.latest;

document.getElementById("built").textContent=S.buildUtc;

var LIVE_ENDPOINT=(document.querySelector('meta[name="athena-live-endpoint"]')||{}).content||"/api/live/free-research?limit=15";
var LIVE_REFRESH_MS=45000;
var liveLastSuccess=null;
function liveState(label,state){
 var el=document.getElementById("liveState");
 el.className="live-status"+(state?" "+state:"");
 document.getElementById("liveStateText").textContent=label;
}
function liveTime(value){
 if(!value)return "—";
 var d=new Date(value);
 return Number.isNaN(d.getTime())?"—":d.toLocaleTimeString("en-IN",{timeZone:"Asia/Kolkata"});
}
function renderLive(payload){
 var rows=Array.isArray(payload.rows)?payload.rows:[];
 var status=String(payload.status||"data_unavailable").toLowerCase();
 var connected=status==="connected"&&Number(payload.quotesReceived||0)>0;
 var noCandidates=status==="no_candidates";
 var source=payload.source||"Upstox Full Market Quotes V3";
 var capturedAt=payload.capturedAt||payload.receivedAt||null;
 var targetSession=payload.targetSession||"—";
 var discoveryAsOf=payload.discoveryAsOf||"—";
 var quoteCount=Number(payload.quotesReceived||0);
 if(connected)liveLastSuccess=Date.now();
 if(connected)liveState(source.toUpperCase()+" CONNECTED","connected");
 else if(noCandidates)liveState("NO RESEARCH DISCOVERIES","");
 else liveState(source.toUpperCase()+(quoteCount>0?" QUOTES STALE":" DATA UNAVAILABLE"), "stale");
 var limitations=Array.isArray(payload.limitations)?payload.limitations.join(" "):"";
 var message=source+" · "+String(payload.expectedDelay||"Request-time private quote snapshot")+
  ". Target session: "+targetSession+". Research data cutoff: "+discoveryAsOf+
  ". Snapshot received: "+(capturedAt||"not supplied")+
  ". Quotes are display-only and never feed back into model scoring. Top-five depth is informational; it is not execution approval. "+
  String(payload.error||payload.unavailableReason||"")+" "+limitations;
 document.getElementById("liveNotice").textContent=message;
 document.getElementById("liveChecked").textContent="Checked "+liveTime(capturedAt);
 document.getElementById("liveKpis").innerHTML=[
  card("Small/Mid EQ candidates",f(payload.candidateCount||0,0),"Validated native focus list"),
  card("Upstox quotes received",f(quoteCount,0),f(payload.candidateCount?100*quoteCount/payload.candidateCount:0,1)+"% quote coverage"),
  card("Fresh quote gate",f(payload.freshQuotesReceived||0,0)+" / "+f(quoteCount,0),"Feed + last trade ≤120s and two-sided depth"),
  card("Research data cutoff",discoveryAsOf,"Latest validated focus session"),
  card("Target session",targetSession,"Indian cash-equity calendar")
 ].join("");
 if(!rows.length){
  document.getElementById("liveTable").innerHTML='<div class="fine">'+h(noCandidates?"No research discoveries passed the current Athena focus gates.":payload.error||"No current Upstox quote rows were returned. No fallback quotes are used.")+'</div>';
  return;
 }
 var html="<div class='tablewrap'><table><thead><tr><th>Rank</th><th>Symbol</th><th>Market cap</th><th>Research score</th><th>LTP</th><th>Day %</th><th>Volume</th><th>Upstox feed time</th><th>Feed / trade age</th><th>Entry status</th><th>Paper trade</th></tr></thead><tbody>";
 rows.forEach(function(row){
  var change=row.changePct===null||row.changePct===undefined?"—":pc(row.changePct);
  var quoteTime=liveTime(row.sourceTimestamp||row.receivedAt);
  var ageText=(row.quoteAgeSeconds===null||row.quoteAgeSeconds===undefined?"—":f(row.quoteAgeSeconds,0)+"s")+
   " / "+(row.lastTradeAgeSeconds===null||row.lastTradeAgeSeconds===undefined?"—":f(row.lastTradeAgeSeconds,0)+"s");
  html+="<tr><td>"+f(row.rank,0)+"</td>"+
   "<td><span class='symbol'>"+h(row.symbol)+"</span></td>"+
   "<td>"+h(row.marketCapClass||"—")+"</td>"+
   "<td>"+f(row.consensusScore)+"</td>"+
   "<td>"+(row.quoteAvailable?f(row.ltp):"—")+"</td>"+
   "<td class='"+(row.changePct===null||row.changePct===undefined?"":cls(row.changePct))+"'>"+change+"</td>"+
   "<td>"+(row.quoteAvailable?f(row.volume,0):"—")+"</td>"+
   "<td>"+quoteTime+"</td>"+
   "<td class='"+(row.quoteFresh?"pos":"neg")+"'>"+ageText+"</td>"+
   "<td>"+h(row.entryStatus||"research_only")+"</td>"+
   "<td>"+(row.paperTradeEligible?"Eligible":"Not approved")+"</td></tr>";
 });
 document.getElementById("liveTable").innerHTML=html+"</tbody></table></div>";
}
async function refreshLive(){
 document.getElementById("liveChecked").textContent="Checking "+new Date().toLocaleTimeString("en-IN",{timeZone:"Asia/Kolkata"});
 if(location.protocol==="file:"){
  liveState("HOSTED UPSTOX ENDPOINT REQUIRED","");
  document.getElementById("liveNotice").textContent="This downloaded HTML artifact runs locally. Private Upstox quote snapshots are available through the hosted, password-protected dashboard. The API token stays server-side and is never sent to the browser.";
  return;
 }
 try{
  var response=await fetch(LIVE_ENDPOINT,{cache:"no-store",headers:{"Accept":"application/json"}});
  var payload=await response.json();
  if(!payload||!Array.isArray(payload.rows)||!payload.status)throw new Error("Upstox research snapshot schema is invalid");
  renderLive(payload);
 }catch(error){
  liveState(liveLastSuccess?"UPSTOX CONNECTION FAILED · SNAPSHOT EXPIRED":"UPSTOX FEED NOT CONNECTED","stale");
  document.getElementById("liveNotice").textContent="Upstox refresh failed: "+String(error.message||error)+". No cached or fallback quote is used.";
  document.getElementById("liveTable").innerHTML='<div class="fine">Current Upstox quote refresh failed. Previous rows are hidden until a new verified snapshot is received.</div>';
 }
}
document.getElementById("refreshLive").addEventListener("click",refreshLive);
refreshLive();
window.setInterval(refreshLive,LIVE_REFRESH_MS);


function renderAssistantSuggestions(){
 var data=D.assistantSuggestions||{status:"not_available",candidates:[]};
 var split=Array.isArray(data.researchCandidates);
 var paperRows=Array.isArray(data.candidates)?data.candidates:[];
 var researchRows=split?data.researchCandidates:paperRows;
 var status=data.status||"not_available";
 var statusLabel=status==="available"?(researchRows.length+" discoveries · "+paperRows.length+" paper candidates"):
  status==="empty"?"No research discoveries":status==="data_blocked"?"Discovery data unavailable":
  status==="invalid"?"Invalid forecast":"Awaiting 08:00 forecast";
 document.getElementById("assistantSuggestionStatus").textContent=statusLabel;
 document.getElementById("assistantSuggestionSummary").textContent=
  (data.forecastDate?"Forecast date "+data.forecastDate+". ":"")+
  (data.targetSession?"Target session "+data.targetSession+". ":"")+
  (data.discoveryAsOf?"Discovery data as of "+data.discoveryAsOf+". ":"")+
  (data.batchId?"Batch "+data.batchId+". ":"")+
  (data.dataCutoff?"Information cutoff "+data.dataCutoff+". ":"")+
  (data.message||"No assistant forecast has been published.");
 var html="";
 function renderCards(rows, mode){
  return rows.map(function(r,i){
   var probs=[];
   if(r.probTop10Pct!==null&&r.probTop10Pct!==undefined)probs.push("Top-10 "+pc(r.probTop10Pct));
   if(r.probTop20Pct!==null&&r.probTop20Pct!==undefined)probs.push("Top-20 "+pc(r.probTop20Pct));
   var upside=r.predictedReturnPct===null||r.predictedReturnPct===undefined?"Not estimated":pc(r.predictedReturnPct);
   var close=r.predictedClosePrice===null||r.predictedClosePrice===undefined?"—":"₹"+f(r.predictedClosePrice);
   var reasons=(Array.isArray(r.rationale)?r.rationale:[String(r.rationale||"")]).filter(Boolean).map(h).join(" ");
   var risks=(Array.isArray(r.riskFlags)?r.riskFlags:[String(r.riskFlags||"")]).filter(Boolean);
   var score=r.consensusScore!==null&&r.consensusScore!==undefined?r.consensusScore:r.radarScore;
   var scoreLabel=mode==="research"?"DISCOVERY RANK ":"PAPER CANDIDATE ";
   var badges='<span class="suggestion-chip">Upside '+upside+'</span><span class="suggestion-chip">Forecast close '+close+'</span>'+
    (probs.length?'<span class="suggestion-chip">'+probs.map(h).join(" · ")+'</span>':'<span class="suggestion-chip">Top-gainer probability not calibrated</span>');
   if(mode==="research"){
    badges='<span class="suggestion-chip">Cross-engine support '+h(r.rankerSupport||"—")+'/3</span>'+
     '<span class="suggestion-chip">Evidence families '+h(r.evidenceFamilyCount||"—")+'</span>'+
     '<span class="suggestion-chip">'+h(r.candidateTier||"Research priority")+'</span>';
   }
   return '<article class="suggestion-card"><div class="suggestion-top"><div><div class="eyebrow">'+scoreLabel+(r.rank||i+1)+' · '+h(r.marketCapClass)+'</div><h3>'+h(r.symbol)+' <span class="series">'+h(r.series||"EQ")+'</span></h3></div><span class="score">'+(score!==null&&score!==undefined?f(score,1):"—")+'</span></div>'+
    '<div class="suggestion-meta">'+badges+'</div>'+
    '<p>'+reasons+'</p>'+(r.catalyst?'<p><strong>Catalyst:</strong> '+h(r.catalyst)+'</p>':'')+
    '<div class="stat"><span>Tradeability</span><strong>'+h(r.tradeabilityStatus||r.tradeability||(mode==="research"?"Research only · not execution-approved":"Review required"))+'</strong></div>'+
    (r.entryConditions?'<div class="stat"><span>Entry condition</span><strong>'+h(r.entryConditions)+'</strong></div>':'')+
    (r.invalidation?'<div class="stat"><span>Invalidation</span><strong>'+h(r.invalidation)+'</strong></div>':'')+
    '<div class="suggestion-risk">'+(risks.length?"Risk flags: "+risks.map(h).join(" · "):"No additional risk flags supplied; market risk remains.")+'</div></article>';
  }).join("");
 }
 if(researchRows.length){
  html+='<div class="eyebrow">RESEARCH DISCOVERIES · '+researchRows.length+' · NOT PAPER-TRADE APPROVALS</div>'+renderCards(researchRows,"research");
 }else if(data.discoveryStatus==="no_discoveries"){
  html+='<div class="fine">The discovery engines completed with valid inputs and found no qualifying research candidates for this session.</div>';
 }else{
  html+='<div class="fine">The research discovery list is unavailable or could not be verified. This is a data-readiness status, not evidence that the market had zero opportunities.</div>';
 }
 if(split){
  html+='<div class="eyebrow" style="margin-top:18px">PAPER-TRADE ADMISSIONS · '+paperRows.length+'</div>';
  if(paperRows.length){
   html+=renderCards(paperRows,"paper");
  }else{
   html+='<div class="fine">No candidates passed the separate paper-trade admission gate. Research discoveries above remain visible and have not been deleted.</div>';
  }
 }
 document.getElementById("assistantSuggestionList").innerHTML=html;
}

renderAssistantSuggestions();
function renderSuggestions(){
 var rows=Array.isArray(D.suggestions)?D.suggestions:[];
 var marketCap=D.marketCap||D.analysis.marketCap||{};
 document.getElementById("suggestionDate").textContent="Research as of "+S.latest;
 document.getElementById("suggestionKpis").innerHTML=[
  card("Eligible candidates",f(rows.length,0),"AMFI Small-/Mid-cap screen"),
  card("Tier 1 exceptional",f(rows.filter(function(r){return r.candidateTier==="Tier 1 · Exceptional"}).length,0),"Higher evidence + stronger turnover"),
  card("Tier 2 speculative",f(rows.filter(function(r){return r.candidateTier==="Tier 2 · Speculative"}).length,0),"Bounded-risk paper candidates"),
  card("AMFI map",marketCap.status==="available"?"Loaded":"Unavailable",marketCap.asOf||"Classification source")
 ].join("");
 if(marketCap.status!=="available"){
  document.getElementById("suggestionNotice").textContent="Suggestions withheld: the official AMFI market-cap classification could not be loaded. Athena will not include Large-cap or unclassified stocks as a workaround.";
 }else{
  document.getElementById("suggestionNotice").textContent="Latest verified end-of-day screen. AMFI classification as of "+marketCap.asOf+". Large-cap and unclassified securities are excluded. These are research candidates, not calibrated probabilities or buy/sell instructions.";
 }
 if(!rows.length){
  document.getElementById("suggestionList").innerHTML='<div class="fine">No Small-/Mid-cap securities currently meet the evidence rules. No candidates will be forced into the list.</div>';
 }else{
  document.getElementById("suggestionList").innerHTML=rows.map(function(r,i){
   var signals=(r.signalTypes||[]).map(h).join(" · ");
   var reasons=(r.rationale||[]).map(h).join(" ");
   var risks=(r.riskFlags||[]);
   return '<article class="suggestion-card"><div class="suggestion-top"><div><div class="eyebrow">RANK '+(i+1)+' · '+h(r.marketCapClass)+' · '+h(r.candidateTier||"Radar")+'</div><h3>'+h(r.symbol)+' <span class="series">'+h(r.series)+'</span></h3></div><span class="score">'+f(r.score,0)+'/100</span></div>'+
    '<div class="suggestion-meta"><span class="suggestion-chip">'+signals+'</span><span class="suggestion-chip">1D '+pc(r.ret1)+'</span><span class="suggestion-chip">5D '+pc(r.ret5)+'</span><span class="suggestion-chip">Rel vol '+(r.relVol===null?"—":f(r.relVol)+"×")+'</span></div>'+
    '<p>'+reasons+'</p><div class="stat"><span>Paper-trade status</span><strong>'+h(r.tradeabilityStatus||"Research only")+'</strong></div>'+
    '<div class="stat"><span>Turnover baseline</span><strong>₹'+f(r.medianTurnover)+' Cr</strong></div>'+
    '<div class="stat"><span>Liquidity</span><strong class="warn">'+h(r.liquidity)+'</strong></div>'+
    '<div class="suggestion-risk">'+(risks.length?"Risk flags: "+risks.map(h).join(" · "):"No additional automated risk flag; normal market risk remains.")+'</div>'+
    '<div class="suggestion-risk">Controls: '+(r.requiredControls||[]).map(h).join(" · ")+'</div></article>';
  }).join("");
 }
 document.getElementById("suggestionMethod").textContent="Method: high-recall union of independent positive momentum, 20-session breakout, early relative-volume ignition and turnover-ignition signals. Tier 1/2 are conditional paper candidates only; confirm price bands, surveillance, live spread/depth, gap risk and stop feasibility. Radar score is a heuristic, not a probability or expected return. No intraday feed is used.";
}
renderSuggestions();
function card(a,b,c,k){return '<div class="card"><div class="label">'+a+'</div><div class="value '+(k||'')+'">'+b+'</div><div class="hint">'+c+'</div></div>'}
document.getElementById("kpis").innerHTML=[
card("Securities scanned",f(S.latestSymbols,0),"All series · equity Radar "+f(S.latestEquitySymbols,0)),
card("Breadth",f(S.adv,0)+" / "+f(S.dec,0),"Advancers / decliners",S.adv>=S.dec?"pos":"neg"),
card("Median daily move",pc(S.median),"Equity series only",cls(S.median)),
card("Reported turnover",money(S.turnover),"Aggregate latest-session turnover"),
card("Extreme movers",f(S.g5,0)+" / "+f(S.l5,0),"Above +5% / below −5%")
].join("");
function chart(id,arr,keys,colors,formatter){var c=document.getElementById(id),ctx=c.getContext("2d"),w=c.clientWidth,ht=c.clientHeight,dp=window.devicePixelRatio||1;c.width=w*dp;c.height=ht*dp;ctx.scale(dp,dp);ctx.clearRect(0,0,w,ht);var vals=[];arr.forEach(function(x){keys.forEach(function(k){vals.push(Number(x[k]||0))})});var mn=Math.min(0,...vals),mx=Math.max(1,...vals),L=42,R=8,T=10,B=24,pw=w-L-R,ph=ht-T-B;ctx.font="10px system-ui";ctx.textAlign="right";for(var i=0;i<=4;i++){var y=T+ph*i/4;ctx.strokeStyle="#263a47";ctx.beginPath();ctx.moveTo(L,y);ctx.lineTo(w-R,y);ctx.stroke();ctx.fillStyle="#8ca2b0";ctx.fillText(formatter(mx-(mx-mn)*i/4),L-5,y+3)}keys.forEach(function(k,z){ctx.beginPath();ctx.strokeStyle=colors[z];ctx.lineWidth=1.8;arr.forEach(function(x,i){var px=L+pw*i/Math.max(1,arr.length-1),py=T+ph*(mx-Number(x[k]||0))/(mx-mn);if(i===0)ctx.moveTo(px,py);else ctx.lineTo(px,py)});ctx.stroke()});ctx.textAlign="center";ctx.fillStyle="#8196a4";[0,.25,.5,.75,1].forEach(function(p){var i=Math.round((arr.length-1)*p);if(arr[i])ctx.fillText(arr[i].date.slice(5),L+pw*p,ht-5)})}
var last=D.daily.slice(-100);
chart("breadth",last,["adv","dec"],["#61c99d","#ec8084"],function(v){return f(v,0)});
chart("turnover",last,["turnover"],["#62d8d0"],function(v){return f(v,0)});
function bars(id,obj){var e=Object.entries(obj||{}).sort(function(a,b){return b[1]-a[1]}),mx=Math.max(1,...e.map(function(x){return x[1]}));document.getElementById(id).innerHTML=e.map(function(x){return '<div class="barrow"><span>'+h(x[0])+'</span><div class="barbg"><div class="barfill" style="width:'+100*x[1]/mx+'%"></div></div><strong>'+f(x[1],0)+'</strong></div>'}).join("")}
bars("seriesbars",S.seriesLatest);bars("allseries",S.seriesAll);bars("liqbars",D.liquidity);bars("assetbars",S.assetClassSymbolCounts);bars("unknownbars",S.unknownSeries);
document.getElementById("extremes").innerHTML=[["Above +5%",S.g5],["Below −5%",S.l5],["SM/ST/SZ SME equity rows · history",S.smeEquityRows],["Non-equity / unclassified latest securities",S.nonEquityLatestSymbols],["Separate SME daily files",S.separateSmeFiles]].map(function(x){return '<div class="stat"><span>'+x[0]+'</span><strong>'+f(x[1],0)+'</strong></div>'}).join("");
function table(rows,mode,limit){var cols=mode==="radar"?["Symbol","Score","1D","5D","20D","Rel vol","Rel turn","Delivery","20D break","Liquidity","Evidence","Discovery"]:mode==="activity"?["Symbol","Rel vol","Qty","1D","Turnover","Liquidity"]:["Symbol","1D","5D","20D","Turnover","Liquidity"];var html="<div class='tablewrap'><table><thead><tr>"+cols.map(function(x){return "<th>"+x+"</th>"}).join("")+"</tr></thead><tbody>";rows.slice(0,limit||100).forEach(function(r){var sym='<span class="symbol">'+h(r.symbol)+'</span><span class="series">'+h(r.series)+'</span>',t="<tr><td>"+sym+"</td>";if(mode==="radar"){t+='<td><span class="score">'+f(r.score,0)+'</span></td><td class="'+cls(r.ret1)+'">'+pc(r.ret1)+'</td><td class="'+cls(r.ret5)+'">'+pc(r.ret5)+'</td><td class="'+cls(r.ret20)+'">'+pc(r.ret20)+'</td><td>'+(r.relVol===null?"—":f(r.relVol)+"×")+'</td><td>'+(r.relTurn===null?"—":f(r.relTurn)+"×")+'</td><td>'+(r.delivery===null?"—":f(r.delivery)+"%")+'</td><td>'+(r.breakout?"Yes":"—")+'</td><td class="warn">'+h(r.liquidity)+'</td><td>'+h(r.evidence)+'</td><td>'+h(r.discovery)+'</td>'}else if(mode==="activity"){t+='<td class="warn">'+(r.relVol===null?"—":f(r.relVol)+"×")+'</td><td>'+f(r.volume,0)+'</td><td class="'+cls(r.ret1)+'">'+pc(r.ret1)+'</td><td>'+money(r.turnover)+'</td><td class="warn">'+h(r.liquidity)+'</td>'}else{t+='<td class="'+cls(r.ret1)+'">'+pc(r.ret1)+'</td><td class="'+cls(r.ret5)+'">'+pc(r.ret5)+'</td><td class="'+cls(r.ret20)+'">'+pc(r.ret20)+'</td><td>'+money(r.turnover)+'</td><td class="warn">'+h(r.liquidity)+'</td>'}html+=t+"</tr>"});return html+"</tbody></table></div>"}

function researchTable(rows){
 if(!rows||!rows.length)return '<div class="fine">No securities met these rules in the latest session. This is a valid result, not a data error.</div>';
 var html="<div class='tablewrap'><table><thead><tr><th>Symbol</th><th>Score</th><th>1D</th><th>5D</th><th>20D</th><th>Rel vol</th><th>Turnover</th><th>Liquidity</th></tr></thead><tbody>";
 rows.forEach(function(r){
  html+='<tr><td><span class="symbol">'+h(r.symbol)+'</span><span class="series">'+h(r.series)+'</span></td>'+
   '<td><span class="score">'+f(r.score,0)+'</span></td>'+
   '<td class="'+cls(r.ret1)+'">'+pc(r.ret1)+'</td>'+
   '<td class="'+cls(r.ret5)+'">'+pc(r.ret5)+'</td>'+
   '<td class="'+cls(r.ret20)+'">'+pc(r.ret20)+'</td>'+
   '<td>'+(r.relVol===null?"—":f(r.relVol)+"×")+'</td>'+
   '<td>'+money(r.turnover)+'</td><td class="warn">'+h(r.liquidity)+'</td></tr>';
 });
 return html+"</tbody></table></div>";
}
var A=D.analysis;
document.getElementById("analysisDate").textContent="As of "+A.asOf;
document.getElementById("analysisRegime").innerHTML="<strong>"+h(A.regime)+"</strong> — "+h(A.rationale);
document.getElementById("analysisKpis").innerHTML=[
 card("Advancers / decliners",f(A.breadth.advancers,0)+" / "+f(A.breadth.decliners,0),"Latest valid daily returns",A.breadth.advancers>=A.breadth.decliners?"pos":"neg"),
 card("5-session participation",f(A.breadth.positive5dPct)+"%","Securities with positive 5D return"),
 card("Volume expansion",f(A.activity.volumeExpanding,0),"At least 1.5× own 20-session median"),
 card("Confirmed breakouts",f(A.activity.volumeConfirmedBreakouts,0),"20-session high + activity + liquidity")
].join("");
document.getElementById("analysisObservations").innerHTML=A.observations.map(function(x){return '<div class="stat"><span>'+h(x)+'</span></div>'}).join("");
document.getElementById("analysisRisk").innerHTML=[
 ["Positive 20-session returns",f(A.breadth.positive20dPct)+"%"],
 ["Thin / very thin liquidity",f(A.risk.thinLiquidityPct)+"% · "+f(A.risk.thinLiquidityCount,0)+" securities"],
 ["Daily return dispersion · IQR",pc(A.breadth.dailyIqrPct)],
 ["Securities with liquidity history",f(A.risk.rowsWithLiquidityHistory,0)+" / "+f(A.risk.activeEquities,0)]
].map(function(x){return '<div class="stat"><span>'+h(x[0])+'</span><strong>'+h(x[1])+'</strong></div>'}).join("");
document.getElementById("analysisMomentum").innerHTML=researchTable(A.momentumWatch);
document.getElementById("analysisBreakouts").innerHTML=researchTable(A.breakoutWatch);

document.getElementById("gainers").innerHTML=table(D.gainers,"gainers",15);
var radarPage=0;
function renderRadar(resetPage){
 if(resetPage===true)radarPage=0;
 var q=document.getElementById("search").value.toUpperCase().trim(),
     s=document.getElementById("rs").value,l=document.getElementById("liq").value,
     discovery=document.getElementById("discovery").value,
     minScore=Number(document.getElementById("minscore").value||0),
     minVol=Number(document.getElementById("minvol").value||0),
     sortKey=document.getElementById("sortBy").value,
     sortOrder=document.getElementById("sortOrder").value,
     source=document.getElementById("rset").value==="gainers"?D.gainers:D.radar;
 var rows=source.filter(function(r){
  return (!q||r.symbol.indexOf(q)>=0)
   &&(s==="all"||(s==="other"?["EQ","BE","BZ","SM","ST","SZ"].indexOf(r.series)<0:r.series===s))
   &&(l==="all"||r.liquidity===l)
   &&(discovery==="all"||r.discovery===discovery)
   &&(r.score!==null&&r.score>=minScore)
   &&(minVol===0||(r.relVol!==null&&r.relVol>=minVol));
 });
 rows.sort(function(a,b){
  var av=a[sortKey],bv=b[sortKey],cmp=0;
  if(av===null||av===undefined)return bv===null||bv===undefined?0:1;
  if(bv===null||bv===undefined)return -1;
  if(typeof av==="string"||typeof bv==="string")cmp=String(av).localeCompare(String(bv));
  else cmp=Number(av)-Number(bv);
  if(cmp===0)cmp=a.symbol.localeCompare(b.symbol);
  return sortOrder==="asc"?cmp:-cmp;
 });
 window.athenaFilteredRadar=rows;
 var requested=document.getElementById("pageSize").value,
     pageSize=requested==="all"?Math.max(1,rows.length):Number(requested),
     pages=Math.max(1,Math.ceil(rows.length/pageSize));
 radarPage=Math.max(0,Math.min(radarPage,pages-1));
 var start=radarPage*pageSize,visible=rows.slice(start,start+pageSize),
     first=rows.length?start+1:0,lastRow=Math.min(start+pageSize,rows.length);
 document.getElementById("radarCount").textContent=rows.length+" matches · showing "+first+"–"+lastRow;
 document.getElementById("radartable").innerHTML=table(visible,"radar",visible.length);
 document.getElementById("pager").innerHTML='<button type="button" id="prevPage" '+(radarPage===0?"disabled":"")+'>← Previous</button><span>Page '+(radarPage+1)+' of '+pages+'</span><button type="button" id="nextPage" '+(radarPage>=pages-1?"disabled":"")+'>Next →</button>';
}
["search","rs","liq","discovery","minscore","minvol","rset","sortBy","sortOrder","pageSize"].forEach(function(id){
 var el=document.getElementById(id);
 el.addEventListener(id==="search"?"input":"change",function(){renderRadar(true)});
});
document.getElementById("resetFilters").addEventListener("click",function(){
 ["rs","liq","discovery","minscore","minvol","rset","sortBy","sortOrder","pageSize"].forEach(function(id){
  var el=document.getElementById(id);
  el.value=({rs:"all",liq:"all",discovery:"all",minscore:"0",minvol:"0",rset:"radar",sortBy:"score",sortOrder:"desc",pageSize:"100"})[id];
 });
 document.getElementById("search").value="";
 renderRadar(true);
});
document.getElementById("pager").addEventListener("click",function(event){
 var button=event.target.closest("button");
 if(!button||button.disabled)return;
 if(button.id==="prevPage")radarPage--;
 if(button.id==="nextPage")radarPage++;
 renderRadar(false);
});
document.getElementById("csvExport").addEventListener("click",function(){
 var rows=window.athenaFilteredRadar||[];
 var keys=["symbol","series","assetClass","close","score","ret1","ret5","ret20","relVol","relTurn","delivery","deliveryPremium","breakout","liquidity","medianTurnover","evidence","discovery"];
 var quote=function(v){return '"'+String(v===null||v===undefined?"":v).replace(/"/g,'""')+'"';};
 var csv=[keys.join(","),...rows.map(function(r){return keys.map(function(k){return quote(r[k])}).join(",")})].join("\r\n");
 var blob=new Blob(["\uFEFF",csv],{type:"text/csv;charset=utf-8"});
 var url=URL.createObjectURL(blob),a=document.createElement("a");
 a.href=url;a.download="athena_radar_"+S.latest+"_filtered.csv";
 document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);
});
document.getElementById("jsonExport").addEventListener("click",function(){
 var rows=window.athenaFilteredRadar||[];
 var exportData={metadata:{project:"Project Athena",session:S.latest,builtUtc:S.buildUtc,recordCount:rows.length,description:"Filtered Radar results; scores are research heuristics, not probabilities."},records:rows};
 var blob=new Blob([JSON.stringify(exportData,null,2)],{type:"application/json;charset=utf-8"});
 var url=URL.createObjectURL(blob),a=document.createElement("a");
 a.href=url;a.download="athena_radar_"+S.latest+"_filtered.json";
 document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);
});
document.getElementById("radartable").addEventListener("click",function(event){
 var row=event.target.closest("tbody tr");
 if(!row)return;
 var symbol=row.querySelector(".symbol")?.textContent||"",
     series=row.querySelector(".series")?.textContent||"",
     item=(window.athenaFilteredRadar||[]).find(function(r){return r.symbol===symbol&&r.series===series});
 if(!item)return;
 document.getElementById("securityTitle").textContent=item.symbol+" · "+item.series;
 document.getElementById("securitySubtitle").textContent=item.group+" · "+item.assetClass;
 var fields=[
  ["Radar score",f(item.score,1)+"/100"],["Evidence strength",item.evidence],["Discovery priority",item.discovery],
  ["Last close",item.close===null?"—":"₹"+f(item.close)],["1-session return",pc(item.ret1)],["5-session return",pc(item.ret5)],
  ["20-session return",pc(item.ret20)],["60-session return",pc(item.ret60)],["120-session return",pc(item.ret120)],["Relative volume",item.relVol===null?"—":f(item.relVol)+"×"],
  ["Relative turnover",item.relTurn===null?"—":f(item.relTurn)+"×"],["Reported turnover",money(item.turnover)],
  ["Traded quantity",f(item.volume,0)],["Delivery percentage",item.delivery===null?"—":f(item.delivery)+"%"],
  ["Delivery vs prior median",item.deliveryPremium===null?"—":f(item.deliveryPremium)+"×"],
  ["Liquidity band",item.liquidity],["20-session breakout",item.breakout?"Above prior 20-session high":"Not detected"]
 ];
 document.getElementById("securityDetails").innerHTML=fields.map(function(x){return '<div class="detail-item"><span>'+h(x[0])+'</span><strong>'+h(x[1])+'</strong></div>'}).join("");
 document.getElementById("securityModal").showModal();
});
document.getElementById("closeSecurityModal").addEventListener("click",function(){
 document.getElementById("securityModal").close();
});
renderRadar();
document.getElementById("voltable").innerHTML=table(D.volume,"activity",40);
document.getElementById("turntable").innerHTML=table(D.turnoverLeaders,"activity",40);
document.getElementById("btcards").innerHTML=D.backtest.map(function(b){return '<div class="bt"><h4>Forward '+b.horizon+'-session return</h4><div class="hint">Top 5% Radar selections</div><div class="big '+cls(b.radar.mean)+'">'+pc(b.radar.mean)+'</div><div class="stat"><span>Median</span><strong>'+pc(b.radar.median)+'</strong></div><div class="stat"><span>Win rate</span><strong>'+pc(b.radar.win)+'</strong></div><div class="stat"><span>Top 1% outcome rate</span><strong>'+pc(b.radar.top1)+'</strong></div><div class="stat"><span>Universe mean</span><strong>'+pc(b.universe.mean)+'</strong></div><div class="stat"><span>Down ≤ −5%</span><strong class="neg">'+pc(b.radar.down5)+'</strong></div><div class="stat"><span>Sessions tested</span><strong>'+f(b.sessions,0)+'</strong></div></div>'}).join("");
document.getElementById("bttable").innerHTML="<div class='tablewrap'><table><thead><tr><th>Horizon</th><th>Radar mean</th><th>Universe mean</th><th>Radar median</th><th>Win rate</th><th>Top 1% rate</th><th>Down ≤ −5%</th></tr></thead><tbody>"+D.backtest.map(function(b){return '<tr><td>'+b.horizon+' sessions</td><td class="'+cls(b.radar.mean)+'">'+pc(b.radar.mean)+'</td><td>'+pc(b.universe.mean)+'</td><td>'+pc(b.radar.median)+'</td><td>'+pc(b.radar.win)+'</td><td>'+pc(b.radar.top1)+'</td><td class="neg">'+pc(b.radar.down5)+'</td></tr>'}).join("")+"</tbody></table></div>";
document.getElementById("qkpis").innerHTML=[card("Verified sessions",f(S.sessions,0)+" / "+f(S.target,0),"Complete archive","pos"),card("Normalized rows",f(S.rows,0),"Security × series × session"),card("Unique symbols",f(S.symbols,0),"Full history"),card("Raw manifest files",f(S.rawManifest,0),"Exchange-date verified"),card("Parquet partitions",f(S.partitions,0),"Monthly datasets")].join("");
document.getElementById("integrity").innerHTML=[["Duplicate security-date keys",S.duplicates],["Invalid/missing close rows",S.badClose],["Exchange-date mismatches",S.dateMismatch],["Separate SME archive files",S.separateSmeFiles],["SM-series rows in historical instrument archives",S.smRows]].map(function(x){return '<div class="stat"><span>'+x[0]+'</span><strong>'+f(x[1],0)+'</strong></div>'}).join("");
document.getElementById("notes").innerHTML=S.notes.map(function(n,i){return '<div class="stat"><span>'+f(i+1,0)+". "+h(n)+'</span></div>'}).join("");
var STOCK_INTELLIGENCE_PANES = ["suggestions", "analysis", "radar", "trade-filter", "consensus"];
function selectStockIntelligencePane(id) {
 var tabs=document.getElementById("stock-intelligence-tabs"),
     panes=document.getElementById("stock-intelligence-panes"),
     pane=document.getElementById(id);
 if(!tabs||!panes||!pane||!pane.classList.contains("si-pane"))return false;
 document.querySelectorAll(".section").forEach(function(x){x.classList.toggle("active",x.id==="stock-intelligence")});
 document.querySelectorAll(".nav button[data-tab]").forEach(function(x){x.classList.toggle("active",x.getAttribute("data-tab")==="stock-intelligence")});
 panes.querySelectorAll(".si-pane").forEach(function(x){
  var selected=x===pane;
  x.classList.toggle("active",selected);
  x.setAttribute("aria-hidden",selected?"false":"true");
 });
 tabs.querySelectorAll("[data-si-tab]").forEach(function(x){
  var selected=x.getAttribute("data-si-tab")===id;
  x.classList.toggle("active",selected);
  x.setAttribute("aria-selected",selected?"true":"false");
  x.setAttribute("tabindex",selected?"0":"-1");
 });
 return true;
}
window.athenaSelectIntelligenceTab=selectStockIntelligencePane;
function tab(id){
 if(STOCK_INTELLIGENCE_PANES.indexOf(id)>=0){selectStockIntelligencePane(id);return;}
 document.querySelectorAll(".section").forEach(function(x){x.classList.toggle("active",x.id===id)});
 document.querySelectorAll(".nav button[data-tab]").forEach(function(x){x.classList.toggle("active",x.getAttribute("data-tab")===id)});
 if(id==="stock-intelligence"){
  var current=document.querySelector("#stock-intelligence-panes .si-pane.active");
  selectStockIntelligencePane(current?current.id:"suggestions");
 }
}
document.querySelectorAll(".nav button[data-tab]").forEach(function(x){x.addEventListener("click",function(){tab(x.getAttribute("data-tab"))})});
document.querySelectorAll("#stock-intelligence-tabs [data-si-tab]").forEach(function(x){x.addEventListener("click",function(){selectStockIntelligencePane(x.getAttribute("data-si-tab"))})});
window.addEventListener("resize",function(){chart("breadth",last,["adv","dec"],["#61c99d","#ec8084"],function(v){return f(v,0)});chart("turnover",last,["turnover"],["#62d8d0"],function(v){return f(v,0)})});
// Experimental machine-learning forecast layer. Kept separate from the
// heuristic Discovery Radar and the production paper-trade admission gates.
async function loadResearchPredictions(){
 var statusEl=document.getElementById("researchPredictionStatus");
 var summaryEl=document.getElementById("researchPredictionSummary");
 var kpisEl=document.getElementById("researchPredictionKpis");
 var tableEl=document.getElementById("researchPredictionTable");
 var noteEl=document.getElementById("researchPredictionNote");
 if(!statusEl||!summaryEl||!kpisEl||!tableEl)return;
 function empty(label,message){
  statusEl.textContent=label;
  summaryEl.textContent=message;
  kpisEl.innerHTML="";
  tableEl.innerHTML='<div class="fine">No current experimental prediction rows are published.</div>';
 }
 try{
  var response=await fetch("./research_predictions.json?ts="+Date.now(),{cache:"no-store",headers:{"Accept":"application/json"}});
  if(!response.ok)throw new Error("Research prediction feed returned HTTP "+response.status);
  var data=await response.json();
  if(!data||data.schemaVersion!==1||!data.predictionStatus)throw new Error("Research prediction schema is invalid");
  var validation=data.validation||{};
  var training=data.training||{};
  var universe=data.universe||{};
  var rows=Array.isArray(data.candidates)?data.candidates:[];
  var target=data.targetSession||"No target session";
  var assessment=validation.researchAssessment||validation.status||"not evaluated";
  statusEl.textContent=data.status==="research_predictions_available"?"EXPERIMENTAL · "+rows.length+" candidates":String(data.status||"not available").replaceAll("_"," ").toUpperCase();
  summaryEl.textContent=
   "Model "+String(data.modelVersion||"unknown")+
   " · Upstox data as of "+String(data.asOf||"unknown")+
   " · target "+target+
   " · generated "+String(data.generatedAt||"timestamp unavailable")+
   ". "+String(data.message||"No additional model status supplied.")+
   " Validation: "+assessment+". Production release is disabled.";
  var lift=validation.top5LiftPercentagePoints;
  var liftLabel=lift===null||lift===undefined?"Not established":pc(lift);
  var liftHint=lift===null||lift===undefined?"Chronological holdout vs momentum baseline": "Top-5 mean return advantage vs momentum baseline";
  kpisEl.innerHTML=[
   card("Training observations",f(training.rows||0,0),f(training.sessions||0,0)+" chronological Upstox sessions"),
   card("Current liquid candidates",f(universe.liquidCandidates||0,0),f(universe.currentCandidatesScored||0,0)+" scored Small/Mid EQ names"),
   card("Walk-forward top-5 lift",liftLabel,liftHint,lift!==null&&lift>0?"pos":lift!==null&&lift<0?"neg":""),
   card("Validation sessions",f(validation.validationSessions||0,0),validation.status==="evaluated"?"Final chronological holdout":"Validation incomplete"),
   card("MAE",validation.maePct===null||validation.maePct===undefined?"Not measured":pc(validation.maePct), "Absolute error in next-session intraday return")
  ].join("");
  if(!rows.length){
   var tournament=validation.challengerTournament||{};
   var challengerRows=Array.isArray(tournament.models)?tournament.models:[];
   var emptyHtml='<div class="fine">'+h(data.message||"No candidates were published for this target session.")+'</div>';
   if(challengerRows.length){
    emptyHtml+='<div class="eyebrow" style="margin-top:14px">CHALLENGER TOURNAMENT · LOCKED BASELINE: '+h(tournament.selectionBaseline||"Not available")+'</div>';
    emptyHtml+='<div class="fine">Selection metrics use earlier folds. The final chronological holdout is used only to accept or reject the preselected model.</div>';
    emptyHtml+='<table><thead><tr><th>Challenger</th><th>Selection lift</th><th>Selection rank IC</th><th>Holdout lift</th><th>Holdout rank IC</th><th>Decision</th></tr></thead><tbody>';
    challengerRows.forEach(function(row){
     var decision=row.holdoutPass&&row.selectionPass?"PASS":row.selectionPass?"FAILED HOLDOUT":"NOT SELECTED";
     var selectionLift=row.selectionTop5LiftVsLockedBaselinePp;
     var holdoutLift=row.holdoutTop5LiftVsLockedBaselinePp;
     emptyHtml+='<tr><td><strong>'+h(row.model)+'</strong></td>'+
      '<td>'+((selectionLift===null||selectionLift===undefined)?"—":pc(selectionLift))+'</td>'+
      '<td>'+((row.selectionRankIcSpearman===null||row.selectionRankIcSpearman===undefined)?"—":f(row.selectionRankIcSpearman,3))+'</td>'+
      '<td>'+((holdoutLift===null||holdoutLift===undefined)?"—":pc(holdoutLift))+'</td>'+
      '<td>'+((row.holdoutRankIcSpearman===null||row.holdoutRankIcSpearman===undefined)?"—":f(row.holdoutRankIcSpearman,3))+'</td>'+
      '<td>'+h(decision)+'</td></tr>';
    });
    emptyHtml+='</tbody></table>';
   }
   tableEl.innerHTML=emptyHtml;
  }else{
   var html="<table><thead><tr><th>Rank</th><th>Symbol</th><th>Market cap</th><th>Predicted next-session open→close</th><th>Top-20% return chance</th><th>Discovery rank</th><th>Median turnover</th><th>Holdout P75 absolute error</th><th>Historical range context</th></tr></thead><tbody>";
   rows.forEach(function(row){
    var holdoutError=row.historicalP75AbsoluteErrorPct===null||row.historicalP75AbsoluteErrorPct===undefined?
      "Not measured":pc(row.historicalP75AbsoluteErrorPct);
    var prob=row.probTop20Pct===null||row.probTop20Pct===undefined?"Withheld":pc(row.probTop20Pct);
    var risk=row.riskDistancePct===null||row.riskDistancePct===undefined?"Not available":pc(row.riskDistancePct);
    var turnover=row.medianTurnoverCr===null||row.medianTurnoverCr===undefined?"—":"₹"+f(row.medianTurnoverCr,2)+" Cr";
    html+="<tr><td>"+f(row.rank,0)+"</td>"+
      "<td><strong>"+h(row.symbol)+"</strong></td>"+
      "<td>"+h(row.marketCapClass||"Unverified")+"</td>"+
      "<td class='"+(Number(row.predictedIntradayReturnPct)>=0?"pos":"neg")+"'>"+pc(row.predictedIntradayReturnPct)+"</td>"+
      "<td>"+h(prob)+"</td>"+
      "<td>"+h(row.discoveryRank===null||row.discoveryRank===undefined?"—":row.discoveryRank)+"</td>"+
      "<td>"+h(turnover)+"</td>"+
      "<td>"+h(holdoutError)+"</td>"+
      "<td>"+h(risk)+"</td></tr>";
   });
   html+="</tbody></table>";
   tableEl.innerHTML=html;
  }
  if(noteEl){
   noteEl.textContent=
    "RESEARCH ONLY. Target is next-session open-to-close return, not a guaranteed gain or a pre-open execution price. The next session's opening price is unknown before the market opens. The risk-distance figure is a historical intraday-range context, not a stop-loss. Paper-trade eligibility is false. The Top-20% figure is the estimated chance of ranking in the next-session top quintile of the liquid EQ training universe, and is shown only if chronological validation clears its research thresholds. Holdout P75 error is empirical absolute error, not a confidence interval. The experimental model is trained on broad liquid main-board EQ history; current Small/Mid-cap labels filter today's candidates only and are not reconstructed retrospectively. Model training permissions and production release remain unverified/disabled.";
  }
 }catch(error){
  empty("FEED UNAVAILABLE","The experimental research prediction feed could not be verified: "+String(error&&error.message||error)+". Discovery Radar remains available independently.");
 }
}
loadResearchPredictions();
