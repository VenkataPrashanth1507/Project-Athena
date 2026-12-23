package com.athena.android

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.InputStreamReader

private data class LocalUiSnapshot(val counts:LocalCounts,val progress:Pair<Long,Long>,val historyAudit:HistoryAudit,val actionAudit:CorporateActionAudit,val hasToken:Boolean,val incrementalFailures:Long)
private val Ink=Color(0xFF0B1020); private val Panel=Color(0xFF151E32); private val Muted=Color(0xFF9AA8BF)
private val Teal=Color(0xFF45D6B5); private val Amber=Color(0xFFFFC66D); private val Red=Color(0xFFFF8585)

@Composable fun AthenaLocalApp(context:android.content.Context, onBack: () -> Unit){
 BackHandler(onBack = onBack)
 val store=remember{AthenaLocalStore(context)};val transfer=remember{AthenaDatabaseTransfer(context,store)};val secure=remember{SecureUpstoxToken(context)};val client=remember{UpstoxDirectClient(store,secure)};val scope= rememberCoroutineScope()
 var tokenInput by remember{mutableStateOf("")};var hasToken by remember{mutableStateOf(secure.read()!=null)};var counts by remember{mutableStateOf(store.counts())};var progress by remember{mutableStateOf(store.progress())}
 var busy by remember{mutableStateOf(false)};var status by remember{mutableStateOf("Local database ready. No Neon connection is used.")};var error by remember{mutableStateOf<String?>(null)}
 var taskProgress by remember{mutableStateOf("")};var tokenValid by remember{mutableStateOf(false)}
 val nseClient=remember{NseBhavcopyMcpClient()};var nseBusy by remember{mutableStateOf(false)};var nseStatus by remember{mutableStateOf("Not connected")};var nseTools by remember{mutableStateOf(listOf<String>())};var nseBreadth by remember{mutableStateOf<String?>(null)}
 var historyAudit by remember{mutableStateOf(store.historyAudit())}
 var actionAudit by remember{mutableStateOf(store.corporateActionAudit())};var fundamentalCounts by remember{mutableStateOf(store.fundamentalCounts())};var intradayCounts by remember{mutableStateOf(store.intradayCounts())};var incrementalFailures by remember{mutableStateOf(store.incrementalFailureCount())};var capCount by remember{mutableStateOf(store.capClassificationCount())}
 suspend fun refreshNow(){
  val snapshot=withContext(Dispatchers.IO){LocalUiSnapshot(store.counts(),store.progress(),store.historyAudit(),store.corporateActionAudit(),secure.read()!=null,store.incrementalFailureCount())}
  counts=snapshot.counts;progress=snapshot.progress;historyAudit=snapshot.historyAudit;actionAudit=snapshot.actionAudit;hasToken=snapshot.hasToken;incrementalFailures=snapshot.incrementalFailures;capCount=withContext(Dispatchers.IO){store.capClassificationCount()};fundamentalCounts=withContext(Dispatchers.IO){store.fundamentalCounts()};intradayCounts=withContext(Dispatchers.IO){store.intradayCounts()}
 }
 fun refresh(){scope.launch{refreshNow()}}

 val exportLauncher=rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/vnd.sqlite3")){uri->
  if(uri!=null){scope.launch{try{withContext(Dispatchers.IO){transfer.exportTo(uri)};status="Database export completed. The SQLite file is saved at your selected location."}catch(e:Exception){error=e.message?: "Database export failed."}}}
 }

 val capImportLauncher=rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()){uri->
  if(uri!=null){scope.launch{busy=true;error=null;try{
   val csv=withContext(Dispatchers.IO){context.contentResolver.openInputStream(uri)?.bufferedReader()?.use{it.readText()}?:kotlin.error("Could not read the selected CSV.")}
   val imported=withContext(Dispatchers.IO){store.importCapClassificationCsv(csv)}
   capCount=withContext(Dispatchers.IO){store.capClassificationCount()}
   status="Imported "+imported+" ISIN cap classifications. Local research now filters to Small/Mid Cap."
  }catch(e:Exception){error=e.message?:"Cap classification import failed."}finally{busy=false}}
  }
 }
 val importLauncher=rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()){uri->
  if(uri!=null){scope.launch{busy=true;error=null;status="Validating selected Athena database…";try{val result=withContext(Dispatchers.IO){transfer.importFrom(uri)};status=result;refresh()}catch(e:Exception){error=e.message?: "Database import failed.";status="Import cancelled. Existing database was not intentionally overwritten."}finally{busy=false}}}
 }

 fun taskAction(label:String,task:suspend ()->Unit):()->Unit = {
  if(!busy){busy=true;error=null;taskProgress=label+" • starting request…";status=label+" started. Waiting for the first provider response."
   scope.launch{try{
    task()
    refreshNow()
    status=when(label){
     "Full historical corpus sync" -> {
      val total=counts.instruments;val completed=historyAudit.completedResponses;val failed=historyAudit.failedResponses;val pending=historyAudit.pendingResponses
      if(failed==0L&&pending==0L) "History responses finished: "+completed+"/"+total+". Review candle counts and session gaps before treating the corpus as training-ready."
      else "History pass ended: "+completed+"/"+total+" responses completed • "+failed+" failed • "+pending+" pending. Failed requests remain visible for retry; the corpus is not complete."
     }
     "Full corporate-action sync" -> {
      val total=counts.instruments;val checked=actionAudit.checkedResponses;val failed=actionAudit.failedResponses;val pending=actionAudit.pendingResponses
      if(failed==0L&&pending==0L) "Corporate-action requests finished: "+checked+"/"+total+". Empty responses are not proof of no historical events; audit evidence before training."
      else "Corporate-action pass ended: "+checked+"/"+total+" checked • "+failed+" failed • "+pending+" pending. Coverage remains incomplete."
     }
     else -> label+" completed. Data saved on this tablet."
    }
   }catch(e:Exception){error=e.message?:"Task failed.";status="Task stopped. Completed records remain saved locally.";refreshNow()}finally{busy=false;taskProgress=""}}
  }
 }
 Box(Modifier.fillMaxSize().background(Ink)){
 Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp).padding(bottom=132.dp),verticalArrangement=Arrangement.spacedBy(14.dp)){
  Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.SpaceBetween,verticalAlignment=Alignment.CenterVertically){
   TextButton(onClick=onBack){Text("‹ RESEARCH DASHBOARD",color=Teal,fontWeight=FontWeight.Bold)}
   Text("LOCAL DATA",fontSize=10.sp,color=Muted,fontWeight=FontWeight.Bold)
  }
  Column(verticalArrangement=Arrangement.spacedBy(3.dp)){Text("ATHENA",fontSize=30.sp,fontWeight=FontWeight.Black,color=Color.White);Text("TABLET DATA ENGINE  •  0.6.0",fontSize=10.sp,color=Teal,letterSpacing=1.6.sp);Text("No Neon. No Render dependency. Your research corpus lives in this device's private SQLite database.",fontSize=12.sp,color=Muted)}

  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(18.dp)){Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)){
   Text("DATABASE BACKUP & RESTORE",fontSize=12.sp,color=Teal,fontWeight=FontWeight.Bold)
   Text("Move an Athena SQLite database into or out of this tablet. Import checks SQLite integrity, Athena schema version and required tables, then preserves the current database as a local backup before replacement.",fontSize=11.sp,color=Muted)
   Button(onClick={exportLauncher.launch("athena-local.db")},enabled=!busy,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("EXPORT DATABASE TO TABLET")}
   OutlinedButton(onClick={importLauncher.launch(arrayOf("*/*"))},enabled=!busy,modifier=Modifier.fillMaxWidth()){Text("IMPORT DATABASE FROM TABLET")}
   Text("Import accepts Athena schema versions 2 through 4. Older schemas are upgraded when opened. A backup of the current database is retained in Athena's private app storage. Never import a database from an unknown source.",fontSize=10.sp,color=Muted)
  }}


  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(18.dp)){Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)){
   Text("SMALL / MID-CAP UNIVERSE",fontSize=12.sp,color=Teal,fontWeight=FontWeight.Bold)
   Text("Only securities explicitly mapped as Small Cap or Mid Cap are eligible for the local research shortlist. Large caps and unknown classifications are excluded.",fontSize=11.sp,color=Muted)
   Text("Verified local mappings: "+capCount,fontSize=12.sp,color=Color.White)
   OutlinedButton(onClick={capImportLauncher.launch(arrayOf("text/*","text/csv","application/csv"))},enabled=!busy,modifier=Modifier.fillMaxWidth()){Text("IMPORT AMFI CAP-CLASSIFICATION CSV")}
   Text("CSV columns required: ISIN, MARKET_CAP_CLASS. Use an official current classification file. Current membership is not historical point-in-time membership.",fontSize=10.sp,color=Amber)
  }}
  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(18.dp)){Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(10.dp)){
   Text("UPSTOX DEVICE CREDENTIAL",fontSize=12.sp,color=Teal,fontWeight=FontWeight.Bold)
   Text(if(hasToken)"An encrypted access token is stored in Android Keystore-backed storage." else "Paste your Upstox access token here. It is encrypted on this device and never sent to Athena's server.",fontSize=12.sp,color=Muted)
   OutlinedTextField(value=tokenInput,onValueChange={tokenInput=it},modifier=Modifier.fillMaxWidth(),label={Text("Upstox access token")},singleLine=true,visualTransformation=PasswordVisualTransformation())
   Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){
    Button(onClick={try{secure.save(tokenInput.trim());tokenInput="";tokenValid=false;refresh();status="Token encrypted and saved locally."}catch(e:Exception){error=e.message}},enabled=tokenInput.isNotBlank()&&!busy,colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("SAVE TOKEN")}
    TextButton(onClick=taskAction("Upstox credential validation"){client.validateToken();tokenValid=true},enabled=hasToken&&!busy){Text("VALIDATE",color=Teal)}
    TextButton(onClick={secure.clear();tokenInput="";tokenValid=false;refresh();status="Stored token cleared."},enabled=hasToken&&!busy){Text("CLEAR",color=Red)}
   }
   Text(if(tokenValid)"Token validation: successful" else "Token validation: "+if(hasToken)"not checked in this session" else "not configured",fontSize=11.sp,color=if(tokenValid)Teal else Amber)
  }}
  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(18.dp)){Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)){
   Text("NSE BHAVCOPY MCP • MARKET CONTEXT",fontSize=12.sp,color=Teal,fontWeight=FontWeight.Bold)
   Text("Read-only connection to the official NSE Bhavcopy MCP. This feed is for on-device market context and display only; it is not written to the Upstox historical corpus or ML training data.",fontSize=11.sp,color=Muted)
   OutlinedButton(onClick={
    if(!nseBusy&&!busy){
     nseBusy=true;nseStatus="Connecting to NSE MCP…";nseTools=emptyList();nseBreadth=null
     scope.launch{
      try{
       val snapshot=nseClient.connectAndRead()
       nseTools=snapshot.tools
       nseBreadth=snapshot.breadth
       nseStatus=snapshot.note
      }catch(e:Exception){
       nseStatus="NSE MCP unavailable: "+(e.message?:"Connection failed.")
      }finally{nseBusy=false}
     }
    }
   },enabled=!nseBusy&&!busy,modifier=Modifier.fillMaxWidth()){
    Text(if(nseBusy)"CONNECTING…" else "CONNECT / REFRESH NSE MCP")
   }
   Text(nseStatus,fontSize=11.sp,color=if(nseStatus.startsWith("NSE MCP unavailable"))Amber else Muted)
   if(nseTools.isNotEmpty())Text("Available tools: "+nseTools.joinToString(" • "),fontSize=10.sp,color=Muted)
   if(!nseBreadth.isNullOrBlank()){
    Text("MARKET BREADTH RESPONSE",fontSize=10.sp,color=Teal,fontWeight=FontWeight.Bold)
    Text(nseBreadth!!,fontSize=11.sp,color=Color.White)
   }
   Text("NSE MCP data is never used for model training. Upstox historical candles remain the only ML training source.",fontSize=10.sp,color=Amber)
  }}
  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(18.dp)){Column(Modifier.fillMaxWidth().padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)){
   Text("FULL TABLET DATA ACQUISITION",fontSize=12.sp,color=Teal,fontWeight=FontWeight.Bold)
   Text("One continuous, resumable run: refresh the Upstox NSE EQ master, complete daily history back to 2000, corporate actions, all seven company-fundamentals datasets, then 30-minute Small/Mid-cap history from 2022 when cap classifications are present. Each stage saves to SQLite before moving on.",fontSize=11.sp,color=Muted)
   Button(onClick=taskAction("Full tablet data acquisition"){
    taskProgress="Stage 1/5 • Upstox NSE EQ instrument master"
    client.syncMaster{n->taskProgress="Stage 1/5 • "+n+" instruments imported";refreshNow()}
    taskProgress="Stage 2/5 • Full daily candles 2000–present"
    client.syncAllHistory{done,total,symbol->taskProgress="Stage 2/5 • "+done+"/"+total+" instruments • "+symbol;refreshNow()}
    taskProgress="Stage 3/5 • Corporate actions"
    client.syncAllActions{done,total,symbol->taskProgress="Stage 3/5 • "+done+"/"+total+" instruments • "+symbol;refreshNow()}
    taskProgress="Stage 4/5 • Company fundamentals"
    client.syncFundamentals{done,saved,symbol,dataset->taskProgress="Stage 4/5 • "+done+" datasets • "+symbol+" • "+dataset;refreshNow()}
    if(withContext(Dispatchers.IO){store.capClassificationCount()}>0) {
     taskProgress="Stage 5/5 • 30-minute Small/Mid-cap history"
     client.syncIntraday30m{done,saved,symbol,detail->taskProgress="Stage 5/5 • "+symbol+" • "+detail;refreshNow()}
    } else {
     taskProgress="Stage 5/5 • Skipped: import official Small/Mid-cap ISIN classification to enable intraday history"
    }
   },enabled=hasToken&&!busy&&counts.instruments>=0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){
    Text("START / RESUME ALL TABLET DATA DOWNLOADS",fontWeight=FontWeight.Bold)
   }
   Text("Keep Athena open and the tablet charging during the first full download. If interrupted, completed daily slices, intraday quarters and company datasets remain saved and are skipped on resume. HTTP 429 pauses the run safely.",fontSize=10.sp,color=Amber)
  }}
  Text("LOCAL CORPUS",fontSize=12.sp,color=Muted,letterSpacing=1.6.sp,fontWeight=FontWeight.Bold)
  Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){MetricCard("NSE EQ instruments",counts.instruments.toString(),Modifier.weight(1f));MetricCard("Daily candles",counts.candles.toString(),Modifier.weight(1f))}
  Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){MetricCard("Corporate actions",counts.actionEvents.toString(),Modifier.weight(1f));MetricCard("With history",counts.instrumentsWithHistory.toString(),Modifier.weight(1f))}
  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(16.dp)){Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(7.dp)){
   Text("HISTORICAL INGESTION",fontWeight=FontWeight.Bold,color=Teal)
   val pct=if(progress.second>0)progress.first*100/progress.second else 0
   Text("Successful history responses: "+progress.first+" / "+progress.second+" ("+pct+"%)",fontSize=13.sp)
   Text("Full daily history from 1 January 2000 through the last completed market session. Upstox allows up to one decade per daily-candle request, so Athena downloads decade slices and checkpoints each slice on the tablet. Interrupted downloads resume at the last uncompleted slice.",fontSize=11.sp,color=Muted)
   Button(onClick=taskAction("Upstox NSE instrument master import"){client.syncMaster{n->taskProgress="Instrument master imported: "+n+" NSE EQ rows";refreshNow()}},enabled=!busy,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("1  IMPORT NSE INSTRUMENT MASTER")}
   Button(onClick=taskAction("Incremental market refresh"){client.refreshIncremental{done,added,symbol,detail->taskProgress="Incremental refresh "+done+" instruments • "+symbol+" • "+detail;refreshNow()}},enabled=hasToken&&!busy&&counts.instrumentsWithHistory>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("2  REFRESH ONLY MISSING MARKET SESSIONS")}
   Text("Incremental refresh starts after each instrument's latest stored session. Existing historical candles are retained; already-checked instruments are skipped for the same market date. Failed instruments remain retryable.",fontSize=10.sp,color=Muted)
   Button(onClick=taskAction("Retry failed incremental updates"){withContext(Dispatchers.IO){store.retryIncrementalFailures()};client.refreshIncremental{done,added,symbol,detail->taskProgress="Retry "+done+" instruments • "+symbol+" • "+detail;refreshNow()}},enabled=hasToken&&!busy&&incrementalFailures>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Amber,contentColor=Ink)){Text("RETRY FAILED INCREMENTAL UPDATES ("+incrementalFailures+")")}
   Button(onClick=taskAction("Historical candles batch"){client.syncHistory(40){n,total,symbol->taskProgress="Historical candles "+n+"/"+total+" • "+symbol;refreshNow()}},enabled=hasToken&&!busy&&historyAudit.pendingResponses>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("3  DOWNLOAD FULL HISTORY FOR NEXT 40")}
   Button(onClick=taskAction("Full historical corpus sync"){client.syncAllHistory{done,total,symbol->taskProgress="Historical corpus "+done+"/"+total+" • "+symbol;refreshNow()}},enabled=hasToken&&!busy&&historyAudit.pendingResponses>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("DOWNLOAD COMPLETE DAILY HISTORY (2000–PRESENT)")}
   Button(onClick=taskAction("Retry failed historical requests"){withContext(Dispatchers.IO){store.retryFailedHistory()};refreshNow()},enabled=!busy&&historyAudit.failedResponses>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Amber,contentColor=Ink)){Text("RETRY FAILED HISTORY")}
   Button(onClick=taskAction("Restart full historical coverage"){withContext(Dispatchers.IO){store.restartFullHistoryCoverage()};refreshNow()},enabled=!busy&&counts.instruments>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Amber,contentColor=Ink)){Text("RESTART FULL HISTORY COVERAGE (KEEP STORED DATA)")}
   Text("Restarting resets coverage checkpoints, not your stored candles. New downloads merge by instrument and session; existing data is retained.",fontSize=10.sp,color=Muted)
   Button(onClick=taskAction("Corporate actions batch"){client.syncActions(40){n,total,symbol->taskProgress="Corporate actions "+n+"/"+total+" • "+symbol;refreshNow()}},enabled=hasToken&&!busy&&actionAudit.pendingResponses>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("4  DOWNLOAD NEXT 40 CORPORATE-ACTION RECORDS")}
   Button(onClick=taskAction("Full corporate-action sync"){client.syncAllActions{done,total,symbol->taskProgress="Corporate actions "+done+"/"+total+" • "+symbol;refreshNow()}},enabled=hasToken&&!busy&&actionAudit.pendingResponses>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("SYNC ALL CORPORATE ACTIONS")}
   Text("COMPANY FUNDAMENTALS",fontSize=12.sp,color=Teal,fontWeight=FontWeight.Bold)
   Text("Saved dataset records: "+fundamentalCounts.first+" • Failed: "+fundamentalCounts.second+" • Seven datasets per ISIN: profile, balance sheet, cash flow, yearly and quarterly income statements, key ratios and shareholding history.",fontSize=10.sp,color=Muted)
   Button(onClick=taskAction("Full company fundamentals sync"){client.syncFundamentals{done,saved,symbol,dataset->taskProgress="Fundamentals "+done+" tasks • "+symbol+" • "+dataset;refreshNow()}},enabled=hasToken&&!busy&&counts.instruments>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("DOWNLOAD ALL COMPANY FUNDAMENTALS")}
   Button(onClick=taskAction("Retry failed fundamentals"){withContext(Dispatchers.IO){store.retryFailedFundamentals()};client.syncFundamentals{done,saved,symbol,dataset->taskProgress="Fundamentals retry "+done+" • "+symbol+" • "+dataset;refreshNow()}},enabled=hasToken&&!busy&&fundamentalCounts.second>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Amber,contentColor=Ink)){Text("RETRY FAILED FUNDAMENTALS")}
   Text("INTRADAY RESEARCH HISTORY",fontSize=12.sp,color=Teal,fontWeight=FontWeight.Bold)
   Text("30-minute OHLCV from January 2022 for ISINs currently classified Small Cap or Mid Cap. Upstox permits one quarter per request; Athena saves each quarter and resumes by instrument. This is the local source for intraday return, range and volatility features.",fontSize=10.sp,color=Muted)
   Text("Stored intraday bars: "+intradayCounts.first+" • Fully covered instruments: "+intradayCounts.second,fontSize=11.sp,color=Color.White)
   Button(onClick=taskAction("Full 30-minute intraday sync"){client.syncIntraday30m{done,saved,symbol,detail->taskProgress="Intraday "+done+" • "+symbol+" • "+detail;refreshNow()}},enabled=hasToken&&!busy&&capCount>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Teal,contentColor=Ink)){Text("DOWNLOAD ALL SMALL/MID 30-MINUTE HISTORY")}
   Button(onClick=taskAction("Retry failed intraday history"){withContext(Dispatchers.IO){store.retryFailedIntraday()};client.syncIntraday30m{done,saved,symbol,detail->taskProgress="Intraday retry "+done+" • "+symbol+" • "+detail;refreshNow()}},enabled=hasToken&&!busy,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Amber,contentColor=Ink)){Text("RETRY FAILED INTRADAY DOWNLOADS")}
   Button(onClick=taskAction("Restart intraday history coverage"){withContext(Dispatchers.IO){store.restartIntradayCoverage()};refreshNow()},enabled=!busy&&intradayCounts.second>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Amber,contentColor=Ink)){Text("RESTART INTRADAY COVERAGE (KEEP STORED BARS)")}
   Button(onClick=taskAction("Retry failed corporate-action requests"){withContext(Dispatchers.IO){store.retryFailedActions()};refreshNow()},enabled=!busy&&actionAudit.failedResponses>0,modifier=Modifier.fillMaxWidth(),colors=ButtonDefaults.buttonColors(containerColor=Amber,contentColor=Ink)){Text("RETRY FAILED CORPORATE ACTIONS")}
   Text(if(!hasToken)"Save an Upstox access token above to enable history and corporate-action downloads." else "Pending history: "+historyAudit.pendingResponses+" • Failed incremental: "+incrementalFailures+" • Pending corporate actions: "+actionAudit.pendingResponses+". Retry failed records separately before another pass.",fontSize=10.sp,color=Muted)
   Text("Throttle: 1.1 seconds between calls. Upstox documents a 2,000-request / 30-minute ceiling. Athena stays below it, stops on HTTP 429 and resumes from saved per-instrument decade checkpoints. Daily history availability begins January 2000.",fontSize=10.sp,color=Muted)
  }}
  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(16.dp)){Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(7.dp)){
   Text("HISTORICAL COVERAGE AUDIT",fontWeight=FontWeight.Bold,color=Teal)
   Text("API responses: "+historyAudit.completedResponses+" successful • "+historyAudit.failedResponses+" failed • "+historyAudit.pendingResponses+" pending",fontSize=12.sp)
   Text("Instruments with candles: "+historyAudit.instrumentsWithCandles+" • Successful empty responses: "+historyAudit.successfulEmptyResponses,fontSize=12.sp)
   Text("Candle-count distribution (not a completeness verdict)",fontSize=11.sp,color=Muted)
   Text("<250: "+historyAudit.below250Rows+"     250–399: "+historyAudit.rows250To399+"     400–499: "+historyAudit.rows400To499+"     500+: "+historyAudit.rows500Plus,fontSize=11.sp)
   Text("Median candles per instrument: "+historyAudit.medianRowsPerInstrument,fontSize=12.sp)
   Text("Available session span: "+(historyAudit.earliestSession?:"—")+" to "+(historyAudit.latestSession?:"—"),fontSize=11.sp,color=Muted)
   Text("A 500+ count is not itself a validation pass. New listings, suspensions and provider history boundaries can shorten an instrument's series. Per-instrument session gaps and eligibility still need checking.",fontSize=10.sp,color=Muted)
  }}
  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(16.dp)){Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(7.dp)){
   Text("CORPORATE-ACTION RESPONSE AUDIT",fontWeight=FontWeight.Bold,color=Teal)
   Text("Successful responses: "+actionAudit.checkedResponses+" / "+counts.instruments,fontSize=12.sp)
   Text("Failed: "+actionAudit.failedResponses+" • Pending: "+actionAudit.pendingResponses,fontSize=12.sp)
   Text("Stored events: "+actionAudit.eventRows+" across "+actionAudit.instrumentsWithEvents+" instruments",fontSize=12.sp)
   Text("A successful response containing no events is not proof that historical corporate-action coverage is complete. Raw event evidence must still be checked before adjusted labels or model training.",fontSize=10.sp,color=Muted)
  }}
  Card(colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(16.dp)){Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(6.dp)){
   Text(if(busy)"SYNC IN PROGRESS" else "ENGINE STATUS",color=Teal,fontWeight=FontWeight.Bold)
   if(busy)CircularProgressIndicator(color=Teal)
   Text(if(busy)taskProgress else status,color=Color.White,fontSize=13.sp)
   if(error!=null)Text(error!!,color=Red,fontSize=12.sp)
   Text("Last local sync: "+(counts.lastSync?:"not yet run"),color=Muted,fontSize=10.sp)
   Text("Data is private to this app. No cloud database, no external backend, no broker order placement.",color=Muted,fontSize=10.sp)
   TextButton(onClick={refresh();status="Local counts refreshed."}){Text("REFRESH LOCAL COUNTS",color=Teal)}
  }}
  Text("NEXT: locally cached market quotes, feature calculations, walk-forward validation and paper research. Prediction release remains blocked until the local corpus passes the same completeness and validation gates.",fontSize=11.sp,color=Muted)
 }
 Card(modifier=Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(horizontal=12.dp, vertical=10.dp),colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(16.dp)){
  Column(Modifier.fillMaxWidth().padding(12.dp),verticalArrangement=Arrangement.spacedBy(4.dp)){
   Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.SpaceBetween,verticalAlignment=Alignment.CenterVertically){
    Text(if(busy)"TASK RUNNING" else "ENGINE STATUS",color=Teal,fontWeight=FontWeight.Bold,fontSize=12.sp)
    if(busy)CircularProgressIndicator(color=Teal,strokeWidth=2.dp,modifier=Modifier.size(18.dp))
   }
   Text(if(busy)taskProgress else status,color=Color.White,fontSize=12.sp)
   Text("History: "+historyAudit.completedResponses+" successful • "+historyAudit.failedResponses+" failed • "+historyAudit.pendingResponses+" pending",color=Muted,fontSize=11.sp)
   if(error!=null)Text(error!!,color=Red,fontSize=12.sp)
  }
 }
}
}
@Composable private fun MetricCard(label:String,value:String,modifier:Modifier=Modifier){
 Card(modifier=modifier,colors=CardDefaults.cardColors(containerColor=Panel),shape=RoundedCornerShape(14.dp)){Column(Modifier.fillMaxWidth().padding(14.dp),verticalArrangement=Arrangement.spacedBy(4.dp)){Text(value,fontSize=23.sp,fontWeight=FontWeight.Bold,color=Color.White);Text(label,fontSize=10.sp,color=Muted)}}
}
